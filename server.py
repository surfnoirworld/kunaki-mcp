#!/usr/bin/env python3
"""
Kunaki MCP Server
Automates CD/DVD/Vinyl manufacturing and fulfillment via Kunaki's HTTP API.

Authentication: Set KUNAKI_USER_ID and KUNAKI_PASSWORD environment variables.
These are never exposed as tool parameters.

Usage:
  pip install mcp httpx
  KUNAKI_USER_ID=your@email.com KUNAKI_PASSWORD=yourpassword python server.py
"""

import json
import os
import re
import xml.etree.ElementTree as ET
from typing import Optional

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field, ConfigDict

# ─── Server ──────────────────────────────────────────────────────────────────

mcp = FastMCP("kunaki_mcp")

KUNAKI_HTTP_URL = "https://Kunaki.com/HTTPService.ASP"
KUNAKI_IMAGE_URL = "https://kunaki.com/ProductImage.ASP"
KUNAKI_BUY_URL = "https://kunaki.com/accounting/sales.asp"

# Image view codes
IMAGE_VIEWS = {
    "front": "FO",
    "back": "BO",
    "front_spine": "FS",
    "back_spine": "BS",
    "left_inside": "LI",
    "right_inside": "RI",
    "box_shot": "BX",
}

# ─── Auth helper ─────────────────────────────────────────────────────────────

def get_credentials() -> tuple[str, str]:
    """Load Kunaki credentials from environment variables."""
    user_id = os.environ.get("KUNAKI_USER_ID", "")
    password = os.environ.get("KUNAKI_PASSWORD", "")
    if not user_id or not password:
        raise ValueError(
            "Kunaki credentials not configured. "
            "Set KUNAKI_USER_ID and KUNAKI_PASSWORD environment variables."
        )
    return user_id, password


# ─── HTTP helper ─────────────────────────────────────────────────────────────

async def kunaki_request(params: list) -> dict:
    """
    Make a GET request to Kunaki's HTTP service and parse the response.

    Kunaki's HTTP service expects repeated plain `ProductId`/`Quantity` query
    params for multi-product orders (NOT indexed `ProductId[0]` syntax — that
    is rejected with "XML Response cannot be loaded"). Pass `params` as a list
    of (key, value) tuples so duplicate keys are preserved.
    """
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(KUNAKI_HTTP_URL, params=params)
        resp.raise_for_status()
        return parse_kunaki_response(resp.text)


def parse_kunaki_response(text: str) -> dict:
    """
    Parse Kunaki's HTTP/XML service response.

    Successful responses are an XML envelope, optionally wrapped in <HTML><BODY>:
        <Response>
          <ErrorCode>0</ErrorCode>
          <ErrorText>success</ErrorText>
          <Option><Description>..</Description><DeliveryTime>..</DeliveryTime><Price>..</Price></Option>
          ...
          <OrderId>567129</OrderId>
          <OrderStatus>SHIPPED</OrderStatus>
          <TrackingType>Fedex</TrackingType>
          <TrackingId>XIU897Z9876</TrackingId>
        </Response>

    A malformed request (e.g. bad param syntax, invalid credentials) returns a
    non-XML stub like "XML xx Response cannot be loaded" with no <Response>.
    """
    result = {}

    # Extract the <Response>...</Response> envelope (may be wrapped in HTML).
    m = re.search(r'<Response>(.*?)</Response>', text, re.DOTALL | re.IGNORECASE)
    if m:
        try:
            root = ET.fromstring(f"<Response>{m.group(1)}</Response>")
            options = []
            for child in root:
                if child.tag.lower() == "option":
                    opt = {c.tag.lower(): (c.text or "").strip() for c in child}
                    options.append({
                        "description": opt.get("description", ""),
                        "delivery_time": opt.get("deliverytime", ""),
                        "price": opt.get("price", ""),
                    })
                else:
                    result[child.tag] = (child.text or "").strip()
            if options:
                result["shipping_options"] = options
            return result
        except ET.ParseError:
            pass

    # No valid <Response> envelope — Kunaki rejected the request outright.
    if "cannot be loaded" in text.lower():
        result["ErrorCode"] = "1"
        result["ErrorText"] = (
            "Kunaki rejected the request format (it returned "
            "'XML Response cannot be loaded'). This usually means malformed "
            "query parameters or invalid credentials."
        )
        return result

    # Last-resort fallback: pull known fields out of whatever text came back.
    for field in ['ErrorCode', 'ErrorText', 'OrderId', 'OrderStatus', 'TrackingType', 'TrackingId']:
        fm = re.search(rf'<{field}>([^<]*)</{field}>', text, re.IGNORECASE)
        if fm:
            result[field] = fm.group(1).strip()

    return result


# ─── Input models ─────────────────────────────────────────────────────────────

class ProductItem(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    product_id: str = Field(
        ...,
        description="Kunaki 10-character Product ID (e.g., 'PX00LRNY2H')",
        min_length=8, max_length=12
    )
    quantity: int = Field(
        ...,
        description="Number of units to order",
        ge=1, le=9999
    )


class ShippingOptionsInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    country: str = Field(
        default="United States",
        description="Destination country (e.g., 'United States', 'United Kingdom', 'Canada'). Must match Kunaki's country list exactly."
    )
    state_province: str = Field(
        default="",
        description="2-letter state/province code for US/Canada (e.g., 'NY', 'CA'). Leave blank for other countries."
    )
    postal_code: str = Field(
        ...,
        description="Destination zip/postal code (e.g., '10004')",
        min_length=4, max_length=12
    )
    products: list[ProductItem] = Field(
        ...,
        description="List of products with product_id and quantity",
        min_length=1, max_length=20
    )


class PlaceOrderInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    recipient_name: str = Field(
        ...,
        description="Full name of the recipient",
        min_length=2, max_length=100
    )
    address1: str = Field(
        ...,
        description="Street address line 1",
        min_length=5, max_length=100
    )
    address2: str = Field(
        default="",
        description="Street address line 2 (apt, suite, etc.)"
    )
    city: str = Field(
        ...,
        description="City name",
        min_length=2, max_length=60
    )
    state_province: str = Field(
        default="",
        description="2-letter state/province code for US/Canada"
    )
    postal_code: str = Field(
        ...,
        description="Zip/postal code",
        min_length=4, max_length=12
    )
    country: str = Field(
        default="United States",
        description="Destination country (must match Kunaki's country list)"
    )
    shipping_description: str = Field(
        ...,
        description="Exact shipping description from kunaki_get_shipping_options (e.g., 'USPS First Class Mail', 'UPS Ground')"
    )
    products: list[ProductItem] = Field(
        ...,
        description="List of products with product_id and quantity",
        min_length=1, max_length=20
    )
    test_mode: bool = Field(
        default=False,
        description="If True, uses TEST mode — no actual order placed, useful for verifying credentials and request format"
    )


class OrderStatusInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    order_id: str = Field(
        ...,
        description="Kunaki Order ID returned from kunaki_place_order",
        min_length=1, max_length=20
    )


class ProductImagesInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    product_id: str = Field(
        ...,
        description="Kunaki 10-character Product ID (e.g., 'PX00LRNY2H')",
        min_length=8, max_length=12
    )


class BuyLinkInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')

    product_id: str = Field(
        ...,
        description="Kunaki 10-character Product ID",
        min_length=8, max_length=12
    )


# ─── Tools ────────────────────────────────────────────────────────────────────

@mcp.tool(
    name="kunaki_get_shipping_options",
    annotations={
        "title": "Get Kunaki Shipping Options",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True
    }
)
async def kunaki_get_shipping_options(params: ShippingOptionsInput) -> str:
    """
    Get available shipping options and costs for a prospective Kunaki order.

    Call this BEFORE placing an order to get the exact ShippingDescription string
    needed for kunaki_place_order. Shipping options vary by country, region,
    and total order size/weight. Returns options like 'USPS First Class Mail',
    'UPS Ground', 'Fedex guaranteed 3-day', and their costs.

    No authentication required.

    Args:
        params (ShippingOptionsInput): Destination address + product list

    Returns:
        str: JSON list of shipping options with description, delivery_time, and price
    """
    query = [
        ("RequestType", "ShippingOptions"),
        ("Country", params.country),
        ("State_Province", params.state_province),
        ("PostalCode", params.postal_code),
    ]

    for product in params.products:
        query.append(("ProductId", product.product_id))
        query.append(("Quantity", str(product.quantity)))

    try:
        result = await kunaki_request(query)
    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"HTTP error from Kunaki: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": str(e)})

    error_code = result.get("ErrorCode", "0")
    if str(error_code) != "0":
        return json.dumps({
            "error": result.get("ErrorText", f"Kunaki error code {error_code}"),
            "error_code": error_code
        })

    options = result.get("shipping_options", [])
    if not options:
        # If no structured options parsed, return raw result for debugging
        return json.dumps({"raw_response": result, "note": "Could not parse shipping options — check product IDs are valid published products"})

    return json.dumps({
        "shipping_options": options,
        "destination": {
            "country": params.country,
            "state": params.state_province,
            "postal_code": params.postal_code
        },
        "products": [p.model_dump() for p in params.products]
    }, indent=2)


@mcp.tool(
    name="kunaki_place_order",
    annotations={
        "title": "Place Kunaki Manufacturing Order",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True
    }
)
async def kunaki_place_order(params: PlaceOrderInput) -> str:
    """
    Place a manufacturing and fulfillment order with Kunaki.

    Kunaki will manufacture the physical product(s) and ship directly to the
    recipient within ~24 hours. Uses KUNAKI_USER_ID and KUNAKI_PASSWORD from
    environment variables — credentials are never passed as parameters.

    Call kunaki_get_shipping_options first to get valid shipping_description values.
    Use test_mode=True to validate the request without placing a real order.

    Pricing: $1.00/unit + shipping for orders ≤10 units to the same address.

    Args:
        params (PlaceOrderInput): Recipient address, shipping method, and product list

    Returns:
        str: JSON with order_id on success, or error details on failure
    """
    try:
        user_id, password = get_credentials()
    except ValueError as e:
        return json.dumps({"error": str(e)})

    mode = "TEST" if params.test_mode else "Live"

    query = [
        ("RequestType", "Order"),
        ("UserId", user_id),
        ("Password", password),
        ("Mode", mode),
        ("Name", params.recipient_name),
        ("Address1", params.address1),
        ("Address2", params.address2),
        ("City", params.city),
        ("State_Province", params.state_province),
        ("PostalCode", params.postal_code),
        ("Country", params.country),
        ("ShippingDescription", params.shipping_description),
    ]

    for product in params.products:
        query.append(("ProductId", product.product_id))
        query.append(("Quantity", str(product.quantity)))

    try:
        result = await kunaki_request(query)
    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"HTTP error from Kunaki: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": str(e)})

    error_code = result.get("ErrorCode", "0")
    if str(error_code) != "0":
        return json.dumps({
            "error": result.get("ErrorText", f"Kunaki error code {error_code}"),
            "error_code": error_code,
            "hint": _error_hint(str(error_code))
        })

    order_id = result.get("OrderId", "")
    if not order_id:
        return json.dumps({"error": "Order placed but no OrderId returned", "raw": result})

    return json.dumps({
        "success": True,
        "order_id": order_id,
        "mode": mode,
        "recipient": params.recipient_name,
        "shipping": params.shipping_description,
        "products": [p.model_dump() for p in params.products],
        "note": "Order accepted. Kunaki will manufacture and ship within ~24 hours. Use kunaki_get_order_status to track."
    }, indent=2)


@mcp.tool(
    name="kunaki_get_order_status",
    annotations={
        "title": "Get Kunaki Order Status",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True
    }
)
async def kunaki_get_order_status(params: OrderStatusInput) -> str:
    """
    Get the current manufacturing and shipping status of a Kunaki order.

    Returns the order status (APPROVED, DECLINED, PENDING, PROCESSING, SHIPPED)
    and a tracking number if the order was shipped via UPS or FedEx.
    USPS First Class Mail is not trackable (TrackingType = 'NA').

    Uses KUNAKI_USER_ID and KUNAKI_PASSWORD from environment variables.

    Args:
        params (OrderStatusInput): The Kunaki order_id to check

    Returns:
        str: JSON with order status, tracking type, and tracking ID if available
    """
    try:
        user_id, password = get_credentials()
    except ValueError as e:
        return json.dumps({"error": str(e)})

    query = [
        ("RequestType", "OrderStatus"),
        ("UserId", user_id),
        ("Password", password),
        ("OrderId", params.order_id),
    ]

    try:
        result = await kunaki_request(query)
    except httpx.HTTPStatusError as e:
        return json.dumps({"error": f"HTTP error from Kunaki: {e.response.status_code}"})
    except Exception as e:
        return json.dumps({"error": str(e)})

    error_code = result.get("ErrorCode", "0")
    if str(error_code) != "0":
        return json.dumps({
            "error": result.get("ErrorText", f"Kunaki error code {error_code}"),
            "error_code": error_code
        })

    order_status = result.get("OrderStatus", "UNKNOWN")
    tracking_type = result.get("TrackingType", "NA")
    tracking_id = result.get("TrackingId", "NA")

    response = {
        "order_id": params.order_id,
        "status": order_status,
        "tracking_type": tracking_type,
        "tracking_id": tracking_id,
        "trackable": tracking_type not in ("NA", ""),
    }

    if tracking_type not in ("NA", "") and tracking_id not in ("NA", ""):
        if tracking_type.lower() == "ups":
            response["tracking_url"] = f"https://www.ups.com/track?tracknum={tracking_id}"
        elif tracking_type.lower() == "fedex":
            response["tracking_url"] = f"https://www.fedex.com/tracking?tracknumbers={tracking_id}"

    return json.dumps(response, indent=2)


@mcp.tool(
    name="kunaki_get_product_images",
    annotations={
        "title": "Get Kunaki Product Image URLs",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False
    }
)
async def kunaki_get_product_images(params: ProductImagesInput) -> str:
    """
    Get all product image URLs for a published Kunaki product.

    Kunaki auto-generates JPEG images of every physical view: front cover,
    back cover, spine, inside panels, and a box shot. These can be used
    in your store, social media, or anywhere you want to display the product.

    No authentication required.

    Args:
        params (ProductImagesInput): The Kunaki Product ID

    Returns:
        str: JSON object with URLs for front, back, front_spine, back_spine,
             left_inside, right_inside, and box_shot views
    """
    pid = params.product_id
    images = {}
    for view_name, st_code in IMAGE_VIEWS.items():
        images[view_name] = f"{KUNAKI_IMAGE_URL}?T=I&ST={st_code}&PID={pid}"

    return json.dumps({
        "product_id": pid,
        "images": images,
        "note": "These are direct JPEG URLs. They will 404 if the product doesn't exist or isn't published."
    }, indent=2)


@mcp.tool(
    name="kunaki_get_buy_link",
    annotations={
        "title": "Get Kunaki PayPal Buy Page Link",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False
    }
)
async def kunaki_get_buy_link(params: BuyLinkInput) -> str:
    """
    Get the hosted PayPal sales page URL for a Kunaki product.

    Kunaki generates a hosted buy page for each product where fans can
    purchase directly. Kunaki charges their card and handles manufacturing
    and fulfillment automatically. Use this URL as your 'Buy Physical' link
    on your website, Bandcamp, or social media.

    No authentication required.

    Args:
        params (BuyLinkInput): The Kunaki Product ID

    Returns:
        str: JSON with the buy page URL and product image URL
    """
    pid = params.product_id
    buy_url = f"{KUNAKI_BUY_URL}?PID={pid}"
    front_image = f"{KUNAKI_IMAGE_URL}?T=I&ST=FO&PID={pid}"

    return json.dumps({
        "product_id": pid,
        "buy_url": buy_url,
        "front_image_url": front_image,
        "note": "Share buy_url as your 'Buy Physical' link. Kunaki handles payment and fulfillment."
    }, indent=2)


# ─── Error hints ──────────────────────────────────────────────────────────────

def _error_hint(code: str) -> str:
    hints = {
        "1": "Request formatted incorrectly — check all required parameters are present",
        "2": "Country element is missing",
        "3": "Country is not valid — must match Kunaki's exact country name list (e.g., 'United States' not 'USA')",
        "4": "State_Province is missing",
        "5": "State_Province is not valid — use 2-letter abbreviation for US/Canada",
        "6": "PostalCode is missing",
        "7": "PostalCode is not valid",
        "8": "ProductId is missing",
        "9": "ProductId is not valid — must be a published Kunaki product",
        "10": "Quantity is missing",
        "11": "Quantity is not valid — must be a positive integer",
        "12": "UserId or Password is not valid — check KUNAKI_USER_ID and KUNAKI_PASSWORD env vars",
        "13": "Mode is not valid — must be 'Live' or 'TEST'",
        "14": "Recipient name is missing",
        "15": "Address1 (street address) is missing",
        "16": "City is missing",
        "17": "ShippingDescription is missing — call kunaki_get_shipping_options first",
        "20": "OrderId element is missing",
        "21": "OrderId is not valid — check the order ID from a previous kunaki_place_order call",
        "100": "Invalid XML syntax in request",
    }
    return hints.get(code, f"See Kunaki documentation for error code {code}")


# ─── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
