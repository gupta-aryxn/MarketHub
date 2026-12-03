"""MarketHub Reusable Responsive Email Templates.

Generates premium branded HTML and plain-text fallback templates for transactional
platform notifications including authentication, orders, fulfillment, seller applications,
and customer support.
"""

from __future__ import annotations

import html
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Sequence


class EmailContent:
    """Container for rendered email subject, HTML body, and plain-text fallback.
    
    Supports attribute access, dictionary key lookup, and tuple unpacking.
    """

    def __init__(self, subject: str, html: str, text: str) -> None:
        self.subject = subject
        self.html = html
        self.text = text

    def __iter__(self):
        return iter((self.subject, self.html, self.text))

    def __getitem__(self, key: int | str) -> str:
        if key in (0, "subject"):
            return self.subject
        if key in (1, "html"):
            return self.html
        if key in (2, "text"):
            return self.text
        raise KeyError(key)

    def __repr__(self) -> str:
        return f"<EmailContent subject={self.subject!r}>"


def _format_currency(amount: Any) -> str:
    """Format decimal or numeric currency value to Indian Rupee (₹) format."""
    try:
        val = Decimal(str(amount))
        return f"₹{val:,.2f}"
    except Exception:
        return f"₹{amount}"


def _wrap_email_layout(title: str, preheader: str, content_html: str) -> str:
    """Wrap content in MarketHub's responsive, branded master layout."""
    current_year = datetime.now(timezone.utc).year
    escaped_title = html.escape(title)
    escaped_preheader = html.escape(preheader)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{escaped_title}</title>
  <!--[if mso]>
  <noscript>
    <xml>
      <o:OfficeDocumentSettings>
        <o:PixelsPerInch>96</o:PixelsPerInch>
      </o:OfficeDocumentSettings>
    </xml>
  </noscript>
  <![endif]-->
  <style>
    body, table, td, a {{ -webkit-text-size-adjust: 100%; -ms-text-size-adjust: 100%; }}
    body {{
      margin: 0;
      padding: 0;
      background-color: #f1f5f9;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      color: #334155;
      line-height: 1.6;
    }}
    .preheader {{
      display: none !important;
      visibility: hidden;
      mso-hide: all;
      font-size: 1px;
      line-height: 1px;
      max-height: 0;
      max-width: 0;
      opacity: 0;
      overflow: hidden;
    }}
    .wrapper {{
      width: 100%;
      table-layout: fixed;
      background-color: #f1f5f9;
      padding: 32px 0;
    }}
    .main-table {{
      max-width: 600px;
      width: 100%;
      margin: 0 auto;
      background-color: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      overflow: hidden;
    }}
    .header {{
      background-color: #0f172a;
      padding: 24px 32px;
      text-align: left;
    }}
    .brand-title {{
      margin: 0;
      color: #ffffff;
      font-size: 22px;
      font-weight: 700;
      letter-spacing: -0.5px;
    }}
    .brand-sub {{
      color: #38bdf8;
      font-size: 12px;
      font-weight: 500;
      margin-top: 4px;
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }}
    .content {{
      padding: 32px;
    }}
    .headline {{
      margin-top: 0;
      margin-bottom: 16px;
      font-size: 20px;
      color: #0f172a;
      font-weight: 700;
    }}
    .paragraph {{
      margin-top: 0;
      margin-bottom: 16px;
      font-size: 15px;
      color: #334155;
      line-height: 1.6;
    }}
    .info-box {{
      background-color: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 6px;
      padding: 18px 20px;
      margin: 20px 0;
    }}
    .data-table {{
      width: 100%;
      border-collapse: collapse;
      margin: 20px 0;
      font-size: 14px;
    }}
    .data-table th {{
      background-color: #f8fafc;
      color: #475569;
      font-weight: 600;
      text-align: left;
      padding: 10px 14px;
      border-bottom: 2px solid #e2e8f0;
    }}
    .data-table td {{
      padding: 12px 14px;
      border-bottom: 1px solid #e2e8f0;
      color: #334155;
    }}
    .data-table tr:last-child td {{
      border-bottom: none;
    }}
    .text-right {{
      text-align: right;
    }}
    .total-row td {{
      font-weight: 700;
      color: #0f172a;
      border-top: 2px solid #cbd5e1;
      border-bottom: none;
    }}
    .badge {{
      display: inline-block;
      padding: 4px 10px;
      border-radius: 12px;
      font-size: 12px;
      font-weight: 600;
    }}
    .badge-approved {{
      background-color: #dcfce7;
      color: #15803d;
    }}
    .badge-rejected {{
      background-color: #fee2e2;
      color: #b91c1c;
    }}
    .badge-info {{
      background-color: #e0f2fe;
      color: #0369a1;
    }}
    .badge-delivered {{
      background-color: #dcfce7;
      color: #166534;
    }}
    .badge-pending {{
      background-color: #fef3c7;
      color: #92400e;
    }}
    .btn {{
      display: inline-block;
      background-color: #0f172a;
      color: #ffffff !important;
      padding: 12px 24px;
      border-radius: 6px;
      font-size: 14px;
      font-weight: 600;
      text-decoration: none;
      margin-top: 8px;
    }}
    .footer {{
      background-color: #f8fafc;
      padding: 24px 32px;
      text-align: center;
      border-top: 1px solid #e2e8f0;
      font-size: 12px;
      color: #64748b;
      line-height: 1.5;
    }}
    .footer a {{
      color: #0284c7;
      text-decoration: none;
    }}
  </style>
</head>
<body>
  <div class="preheader">{escaped_preheader}</div>
  <table role="presentation" class="wrapper" cellpadding="0" cellspacing="0">
    <tr>
      <td align="center">
        <table role="presentation" class="main-table" cellpadding="0" cellspacing="0">
          <tr>
            <td class="header">
              <div class="brand-title">MarketHub</div>
              <div class="brand-sub">Multi-Vendor Commerce Platform</div>
            </td>
          </tr>
          <tr>
            <td class="content">
              {content_html}
            </td>
          </tr>
          <tr>
            <td class="footer">
              <p style="margin: 0 0 6px 0;"><strong>MarketHub Inc.</strong> — Verified Merchant Marketplace</p>
              <p style="margin: 0 0 6px 0;">This is an automated transactional message regarding your MarketHub account or order.</p>
              <p style="margin: 0; color: #94a3b8;">&copy; {current_year} MarketHub. All rights reserved.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""


# =============================================================================
# 1. Welcome Email
# =============================================================================

def build_welcome_email(user_name: str, user_email: str) -> EmailContent:
    """Generate welcome email for newly registered buyers and merchants."""
    clean_name = html.escape(user_name.strip() or "Valued Customer")
    clean_email = html.escape(user_email.strip())

    subject = "Welcome to MarketHub — Your Account is Ready"
    preheader = f"Welcome to MarketHub, {clean_name}! Start exploring authentic boutiques today."

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Welcome to MarketHub, {clean_name}!</h2>
          <p class="paragraph">
            Thank you for creating an account on MarketHub. We are thrilled to welcome you to our community of verified independent brands, boutique creators, and conscious shoppers.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 8px 0; font-size: 14px; font-weight: 600; color: #0f172a;">Account Overview</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #475569;"><strong>Full Name:</strong> {clean_name}</p>
            <p style="margin: 0; font-size: 14px; color: #475569;"><strong>Email Address:</strong> {clean_email}</p>
          </div>
          <p class="paragraph">
            Here are a few things you can do right now:
          </p>
          <ul style="padding-left: 20px; margin-bottom: 24px; color: #334155; font-size: 14px;">
            <li style="margin-bottom: 8px;">Discover curated artisanal products from independent sellers across India.</li>
            <li style="margin-bottom: 8px;">Save items to your personal wishlist and track price drops.</li>
            <li style="margin-bottom: 8px;">Interested in selling? Apply to become a MarketHub verified merchant anytime from your profile.</li>
          </ul>
          <p style="margin-bottom: 0;">
            <a href="http://localhost:5173" class="btn">Explore Marketplace</a>
          </p>
        """,
    )

    text_body = f"""Welcome to MarketHub, {user_name}!

Thank you for creating an account on MarketHub. Your account is active and ready to use.

Account Details:
- Name: {user_name}
- Email: {user_email}

Start exploring curated items from verified boutique sellers today:
http://localhost:5173

Best regards,
The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 2. Buyer Order Confirmation
# =============================================================================

def build_order_confirmation_email(
    customer_name: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    subtotal: Any,
    shipping_fee: Any,
    discount_amount: Any,
    total_amount: Any,
    shipping_address: str,
    payment_method: str = "COD",
) -> EmailContent:
    """Generate detailed order receipt email for customers after checkout."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order_no = html.escape(order_number.strip())
    clean_address = html.escape(shipping_address.strip()).replace("\n", "<br>")
    clean_payment_method = html.escape(str(payment_method).upper())

    subject = f"Order Confirmed: #{clean_order_no} — MarketHub"
    preheader = f"Thank you for your order #{clean_order_no}! We have received your purchase."

    # Build HTML rows for items
    rows_html = []
    text_item_lines = []
    for item in items:
        p_name = html.escape(str(item.get("product_name") or "Product"))
        v_title = item.get("variant_title")
        v_str = f" <span style='color: #64748b; font-size: 12px;'>({html.escape(str(v_title))})</span>" if v_title else ""
        qty = int(item.get("quantity") or 1)
        price_val = _format_currency(item.get("unit_price") or 0)
        sub_val = _format_currency(item.get("subtotal") or (qty * (item.get("unit_price") or 0)))

        rows_html.append(f"""
          <tr>
            <td><strong>{p_name}</strong>{v_str}</td>
            <td class="text-right">{qty}</td>
            <td class="text-right">{price_val}</td>
            <td class="text-right"><strong>{sub_val}</strong></td>
          </tr>
        """)
        var_text = f" ({v_title})" if v_title else ""
        text_item_lines.append(f"- {item.get('product_name')}{var_text} x {qty} @ {price_val} = {sub_val}")

    items_table_html = "\n".join(rows_html)
    subtotal_fmt = _format_currency(subtotal)
    shipping_fmt = _format_currency(shipping_fee)
    discount_fmt = _format_currency(discount_amount)
    total_fmt = _format_currency(total_amount)

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Thank you for your order!</h2>
          <p class="paragraph">
            Hi {clean_name}, we have received your order <strong>#{clean_order_no}</strong>. The boutique merchants fulfilling your items have been notified and are preparing your package.
          </p>

          <table role="presentation" class="data-table" cellpadding="0" cellspacing="0">
            <thead>
              <tr>
                <th>Item</th>
                <th class="text-right">Qty</th>
                <th class="text-right">Price</th>
                <th class="text-right">Total</th>
              </tr>
            </thead>
            <tbody>
              {items_table_html}
              <tr>
                <td colspan="3" class="text-right" style="color: #64748b;">Subtotal</td>
                <td class="text-right">{subtotal_fmt}</td>
              </tr>
              <tr>
                <td colspan="3" class="text-right" style="color: #64748b;">Shipping Fee</td>
                <td class="text-right">{shipping_fmt}</td>
              </tr>
              <tr>
                <td colspan="3" class="text-right" style="color: #64748b;">Discount</td>
                <td class="text-right" style="color: #16a34a;">-{discount_fmt}</td>
              </tr>
              <tr class="total-row">
                <td colspan="3" class="text-right" style="font-size: 15px;">Order Total</td>
                <td class="text-right" style="font-size: 16px; color: #0f172a;">{total_fmt}</td>
              </tr>
            </tbody>
          </table>

          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Shipping Information</p>
            <p style="margin: 0 0 8px 0; font-size: 14px; color: #334155;">{clean_address}</p>
            <p style="margin: 0; font-size: 13px; color: #64748b;">Payment Method: <strong>{clean_payment_method}</strong></p>
          </div>

          <p class="paragraph" style="margin-bottom: 0;">
            You will receive another update as soon as your items are dispatched with courier tracking information.
          </p>
        """,
    )

    items_text_block = "\n".join(text_item_lines)
    text_body = f"""MarketHub Order Confirmation

Order Number: #{order_number}
Customer: {customer_name}
Payment Method: {payment_method}

Items Purchased:
{items_text_block}

--------------------------------------------------
Subtotal:     {subtotal_fmt}
Shipping Fee: {shipping_fmt}
Discount:    -{discount_fmt}
Total Amount: {total_fmt}
--------------------------------------------------

Shipping Address:
{shipping_address}

We will notify you with tracking information as soon as your order ships.
Thank you for supporting independent merchants on MarketHub!
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 3. Seller New Order Notification
# =============================================================================

def build_seller_order_email(
    seller_name: str,
    shop_name: str,
    order_number: str,
    items: Sequence[dict[str, Any]],
    seller_subtotal: Any,
    shipping_address: str,
) -> EmailContent:
    """Notify a merchant that a new order containing their products was placed."""
    clean_seller = html.escape(seller_name.strip() or "Merchant")
    clean_shop = html.escape(shop_name.strip() or "Your Store")
    raw_shop = shop_name.strip() or "Your Store"
    raw_order_no = order_number.strip()
    clean_order_no = html.escape(raw_order_no)
    clean_address = html.escape(shipping_address.strip()).replace("\n", "<br>")

    subject = f"New Order Received: #{raw_order_no} — {raw_shop}"
    preheader = f"Great news! You received a new customer order #{raw_order_no} on MarketHub."

    rows_html = []
    text_item_lines = []
    for item in items:
        p_name = html.escape(str(item.get("product_name") or "Product"))
        v_title = item.get("variant_title")
        v_str = f" <span style='color: #64748b; font-size: 12px;'>({html.escape(str(v_title))})</span>" if v_title else ""
        qty = int(item.get("quantity") or 1)
        price_val = _format_currency(item.get("unit_price") or 0)
        sub_val = _format_currency(item.get("subtotal") or (qty * (item.get("unit_price") or 0)))

        rows_html.append(f"""
          <tr>
            <td><strong>{p_name}</strong>{v_str}</td>
            <td class="text-right">{qty}</td>
            <td class="text-right">{price_val}</td>
            <td class="text-right"><strong>{sub_val}</strong></td>
          </tr>
        """)
        var_text = f" ({v_title})" if v_title else ""
        text_item_lines.append(f"- {item.get('product_name')}{var_text} x {qty} @ {price_val} = {sub_val}")

    items_table_html = "\n".join(rows_html)
    seller_subtotal_fmt = _format_currency(seller_subtotal)

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">New Order Received!</h2>
          <p class="paragraph">
            Hello {clean_seller}, you have received a new order on MarketHub for <strong>{clean_shop}</strong>. Please prepare the items below for dispatch.
          </p>

          <table role="presentation" class="data-table" cellpadding="0" cellspacing="0">
            <thead>
              <tr>
                <th>Product</th>
                <th class="text-right">Qty</th>
                <th class="text-right">Unit Price</th>
                <th class="text-right">Subtotal</th>
              </tr>
            </thead>
            <tbody>
              {items_table_html}
              <tr class="total-row">
                <td colspan="3" class="text-right">Your Item Subtotal</td>
                <td class="text-right">{seller_subtotal_fmt}</td>
              </tr>
            </tbody>
          </table>

          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Customer Delivery Address</p>
            <p style="margin: 0; font-size: 14px; color: #334155;">{clean_address}</p>
          </div>

          <p class="paragraph">
            Please log in to your Seller Dashboard to mark these items as ready to ship and provide tracking details.
          </p>
          <p style="margin-bottom: 0;">
            <a href="http://localhost:5173/seller" class="btn">Open Seller Dashboard</a>
          </p>
        """,
    )

    items_text_block = "\n".join(text_item_lines)
    text_body = f"""New Order Notification — MarketHub

Shop: {shop_name}
Order Number: #{order_number}

Items Ordered:
{items_text_block}

Your Item Subtotal: {seller_subtotal_fmt}

Customer Shipping Address:
{shipping_address}

Please fulfill this order promptly via your Seller Dashboard:
http://localhost:5173/seller
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 4. Order Cancellation
# =============================================================================

def build_order_cancellation_email(
    customer_name: str,
    order_number: str,
    cancellation_reason: str,
    item_name: str | None = None,
    quantity: int | None = None,
    shop_name: str | None = None,
) -> EmailContent:
    """Notify buyer that an order or line item has been cancelled."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order_no = html.escape(order_number.strip())
    clean_reason = html.escape(cancellation_reason.strip() or "Cancelled per merchant request.")
    clean_item = html.escape(item_name.strip()) if item_name else None
    clean_shop = html.escape(shop_name.strip()) if shop_name else None

    if clean_item:
        subject = f"Order Item Cancelled: #{clean_order_no} — MarketHub"
        preheader = f"An item from order #{clean_order_no} has been cancelled by the merchant."
        headline = "An item in your order has been cancelled"
        item_info = f"""
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Cancelled Product:</strong> {clean_item}{f' (Qty: {quantity})' if quantity else ''}</p>
            {f'<p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Merchant / Shop:</strong> {clean_shop}</p>' if clean_shop else ''}
        """
    else:
        subject = f"Order Cancelled: #{clean_order_no} — MarketHub"
        preheader = f"Your order #{clean_order_no} has been cancelled successfully."
        headline = "Your order has been cancelled"
        item_info = ""

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">{headline}</h2>
          <p class="paragraph">
            Hi {clean_name}, this email confirms that {'an item in order' if clean_item else 'order'} <strong>#{clean_order_no}</strong> has been cancelled.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Cancellation Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Order Number:</strong> #{clean_order_no}</p>
            {item_info}
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Reason:</strong> {clean_reason}</p>
          </div>
          <p class="paragraph">
            If this was a prepaid order, any initiated payment reversal will be processed according to our refund policy.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            If you did not request this cancellation or have any questions, please reach out to our Customer Support team.
          </p>
        """,
    )

    text_body = f"""MarketHub Order Cancellation Notice

Hi {customer_name},

{'An item in order' if item_name else 'Order'} #{order_number} has been cancelled.
{f'Product: {item_name} (Qty: {quantity})' if item_name else ''}
{f'Merchant: {shop_name}' if shop_name else ''}
Reason for cancellation:
{cancellation_reason}

If you have questions or need assistance, please contact MarketHub Customer Support.

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)


def build_seller_order_cancellation_email(
    seller_name: str,
    shop_name: str,
    order_number: str,
    customer_name: str,
    cancellation_reason: str,
    items: Sequence[dict[str, Any]],
) -> EmailContent:
    """Notify a merchant that a customer has cancelled an order containing their products."""
    clean_seller = html.escape(seller_name.strip() or "Merchant")
    clean_shop = html.escape(shop_name.strip() or "Your Store")
    raw_order_no = order_number.strip()
    clean_order_no = html.escape(raw_order_no)
    clean_customer = html.escape(customer_name.strip() or "Customer")
    clean_reason = html.escape(cancellation_reason.strip() or "Cancelled by customer before shipment.")

    subject = f"Order Cancelled by Customer: #{raw_order_no} — {shop_name.strip() or 'Your Store'}"
    preheader = f"Notice: Customer has cancelled order #{raw_order_no}. Restocked items from your shop."

    rows_html = []
    text_item_lines = []
    for item in items:
        p_name = html.escape(str(item.get("product_name") or "Product"))
        v_title = item.get("variant_title")
        v_str = f" <span style='color: #64748b; font-size: 12px;'>({html.escape(str(v_title))})</span>" if v_title else ""
        qty = int(item.get("quantity") or 1)
        price_val = _format_currency(item.get("unit_price") or 0)
        sub_val = _format_currency(item.get("subtotal") or (qty * (item.get("unit_price") or 0)))

        rows_html.append(f"""
          <tr>
            <td><strong>{p_name}</strong>{v_str}</td>
            <td class="text-right">{qty}</td>
            <td class="text-right">{price_val}</td>
            <td class="text-right"><strong>{sub_val}</strong></td>
          </tr>
        """)
        var_text = f" ({v_title})" if v_title else ""
        text_item_lines.append(f"- {item.get('product_name')}{var_text} x {qty} @ {price_val} = {sub_val}")

    items_table_html = "\n".join(rows_html)

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Customer Order Cancellation Notice</h2>
          <p class="paragraph">
            Hello {clean_seller}, the customer has cancelled order <strong>#{clean_order_no}</strong> for <strong>{clean_shop}</strong> prior to shipment.
          </p>

          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Cancellation Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Order Number:</strong> #{clean_order_no}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Customer Name:</strong> {clean_customer}</p>
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Reason:</strong> {clean_reason}</p>
          </div>

          <p class="paragraph" style="margin-top: 16px; font-weight: 600; color: #0f172a;">
            Cancelled Products (Inventory Automatically Restocked):
          </p>
          <table role="presentation" class="data-table" cellpadding="0" cellspacing="0">
            <thead>
              <tr>
                <th>Product</th>
                <th class="text-right">Qty</th>
                <th class="text-right">Unit Price</th>
                <th class="text-right">Subtotal</th>
              </tr>
            </thead>
            <tbody>
              {items_table_html}
            </tbody>
          </table>

          <p class="paragraph" style="margin-top: 16px; color: #64748b; font-size: 13px;">
            No fulfillment action is required from your side. Your shop inventory has been automatically restored.
          </p>
        """,
    )

    text_items = "\n".join(text_item_lines)
    text_body = f"""MarketHub - Order Cancelled by Customer

Hello {seller_name},

Customer {customer_name} has cancelled order #{order_number} for {shop_name}.

Reason:
{cancellation_reason}

Cancelled Items (Inventory Restocked):
{text_items}

No fulfillment action is required. Your inventory has been restored automatically.

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 5. Order Shipped / Tracking Update
# =============================================================================

def build_order_shipped_email(
    customer_name: str,
    order_number: str,
    item_name: str,
    carrier_name: str,
    tracking_number: str,
    tracking_url: str | None = None,
) -> EmailContent:
    """Notify buyer that an ordered item has shipped with tracking details."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order_no = html.escape(order_number.strip())
    clean_item = html.escape(item_name.strip())
    clean_carrier = html.escape(carrier_name.strip() or "Standard Courier")
    clean_tracking = html.escape(tracking_number.strip() or "Pending")

    subject = f"Your Item Has Shipped: #{clean_order_no} — MarketHub"
    preheader = f"Great news! {clean_item} has been dispatched and is on its way."

    tracking_button_html = ""
    if tracking_url:
        safe_url = html.escape(tracking_url.strip())
        tracking_button_html = f'<p style="margin-top: 20px;"><a href="{safe_url}" class="btn">Track Your Package</a></p>'

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Your package is on its way!</h2>
          <p class="paragraph">
            Hi {clean_name}, an item from your order <strong>#{clean_order_no}</strong> has shipped.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Shipment Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Item:</strong> {clean_item}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Carrier:</strong> {clean_carrier}</p>
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Tracking Number:</strong> {clean_tracking}</p>
          </div>
          {tracking_button_html}
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for shopping with MarketHub!
          </p>
        """,
    )

    track_url_text = f"\nTrack package: {tracking_url}" if tracking_url else ""
    text_body = f"""MarketHub Shipment Notification

Hi {customer_name},

An item from your order #{order_number} has shipped!

Item: {item_name}
Carrier: {carrier_name}
Tracking Number: {tracking_number}{track_url_text}

Thank you for choosing MarketHub!
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 6. Seller Application Approval
# =============================================================================

def build_seller_application_approval_email(
    user_name: str,
    shop_name: str,
) -> EmailContent:
    """Notify applicant that their merchant boutique application has been approved."""
    clean_name = html.escape(user_name.strip() or "Merchant")
    clean_shop = html.escape(shop_name.strip() or "Your Shop")

    subject = "Welcome to MarketHub — Your Seller Application Is Approved!"
    preheader = f"Congratulations {clean_name}! Your application for \"{clean_shop}\" is approved."

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Congratulations! You're Approved.</h2>
          <p class="paragraph">
            Welcome to MarketHub, <strong>{clean_name}</strong>! Your application to become a verified merchant for <strong>"{clean_shop}"</strong> has been reviewed and approved by our curation team.
          </p>
          <div class="info-box" style="border-left: 4px solid #16a34a;">
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #166534; font-weight: 600;">Status: Approved <span class="badge badge-approved">ACTIVE</span></p>
            <p style="margin: 0; font-size: 13px; color: #334155;">Your account now has full boutique seller privileges.</p>
          </div>
          <p class="paragraph">
            You can now access your Seller Dashboard to set up your storefront branding, add your catalog, manage inventory, and process orders.
          </p>
          <p style="margin-bottom: 0;">
            <a href="http://localhost:5173/seller" class="btn">Go to Seller Dashboard</a>
          </p>
        """,
    )

    # Exact plain-text fallback matching existing notifications.py contract
    text_body = f"""Welcome to MarketHub — Your Seller Application Is Approved!

Congratulations! Your application to become a MarketHub seller for "{shop_name}" has been approved.

You can now log in to MarketHub and proceed to your Seller Dashboard to set up your shop and manage your products.

Welcome aboard!
— The MarketHub Merchant Curation Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 7. Seller Application Rejection
# =============================================================================

def build_seller_application_rejection_email(
    user_name: str,
    shop_name: str,
    reason: str,
    eligible_date: str,
) -> EmailContent:
    """Notify applicant that their merchant application was declined with feedback."""
    clean_name = html.escape(user_name.strip() or "Applicant")
    clean_shop = html.escape(shop_name.strip() or "Your Shop")
    clean_reason = html.escape(reason.strip() or "Incomplete business documentation.")
    clean_eligible_date = html.escape(eligible_date.strip())

    subject = "MarketHub Seller Application Update"
    preheader = f"Update regarding your merchant application for \"{clean_shop}\"."

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Seller Application Update</h2>
          <p class="paragraph">
            Dear {clean_name}, thank you for your interest in joining MarketHub as a merchant for <strong>"{clean_shop}"</strong>.
          </p>
          <p class="paragraph">
            After careful review of your application, our merchant curation team is unable to approve it at this time.
          </p>
          <div class="info-box" style="border-left: 4px solid #dc2626;">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #991b1b; text-transform: uppercase;">Feedback from Curation Team</p>
            <p style="margin: 0 0 8px 0; font-size: 14px; color: #334155;">{clean_reason}</p>
            <p style="margin: 0; font-size: 13px; color: #64748b;">You may reapply after: <strong>{clean_eligible_date}</strong></p>
          </div>
          <p class="paragraph">
            We encourage you to address the feedback above. Once the reapplication cooldown period has elapsed, you are welcome to submit an updated application.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for your patience and interest in MarketHub.
          </p>
        """,
    )

    # Exact plain-text fallback matching existing notifications.py contract
    text_body = f"""MarketHub Seller Application Update

Thank you for applying to become a MarketHub seller for "{shop_name}".

After reviewing your application, we are unable to approve it at this time.

Reason for rejection: {reason}

You may submit a new application after {eligible_date}. We encourage you to address the points mentioned above before reapplying.

Thank you for your interest in MarketHub. We welcome you to apply again once you are eligible.
— The MarketHub Merchant Curation Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 8. Customer Support Ticket Reply
# =============================================================================

def build_support_reply_email(
    recipient_name: str,
    ticket_id: int | str,
    subject: str,
    reply_text: str,
    admin_name: str,
) -> EmailContent:
    """Generate customer notification when an admin or seller replies to a support query."""
    clean_name = html.escape(recipient_name.strip() or "Customer")
    clean_ticket_id = html.escape(str(ticket_id))
    clean_subject = html.escape(subject.strip())
    clean_reply = html.escape(reply_text.strip()).replace("\n", "<br>")
    clean_admin = html.escape(admin_name.strip() or "Customer Support")

    email_subject = f"Re: [MarketHub Support #SQ-{clean_ticket_id}] {subject.strip()}"
    preheader = f"An administrator replied to your ticket #SQ-{clean_ticket_id}."

    html_body = _wrap_email_layout(
        title=email_subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">New Reply to Support Ticket #SQ-{clean_ticket_id}</h2>
          <p class="paragraph">
            Hello {clean_name}, an administrator has replied to your inquiry: <strong>"{clean_subject}"</strong>.
          </p>
          <div class="info-box" style="border-left: 4px solid #0284c7; background-color: #f0f9ff;">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0369a1;">Reply from {clean_admin}:</p>
            <div style="font-size: 14px; color: #0f172a; line-height: 1.6;">{clean_reply}</div>
          </div>
          <p class="paragraph" style="margin-bottom: 0;">
            If you have additional questions, you can continue this conversation or reply directly through the MarketHub Support Portal.
          </p>
        """,
    )

    # Exact plain-text fallback matching existing notifications.py contract
    text_body = f"""Hello {recipient_name},

An administrator has replied to your MarketHub support ticket #SQ-{ticket_id} ("{subject}"):

----------------------------------------------------------------------
{reply_text}
----------------------------------------------------------------------

Best regards,
{admin_name}
MarketHub Customer Support Team
"""
    return EmailContent(email_subject, html_body, text_body)


# =============================================================================
# 9. Return / Exchange Request Confirmation (Buyer)
# =============================================================================

def build_return_requested_email(
    customer_name: str,
    order_number: str,
    product_name: str,
    request_type: str,
    return_id: int | str,
) -> EmailContent:
    """Notify buyer that their return, exchange, or replacement request was submitted."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order = html.escape(str(order_number).strip())
    clean_product = html.escape(str(product_name).strip())
    clean_type = html.escape(str(request_type).upper())
    type_title = request_type.strip().title()

    subject = f"{type_title} Request Received: #{order_number} — MarketHub"
    preheader = f"Your {type_title.lower()} request #{return_id} for order #{order_number} has been received."

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">{type_title} Request Received</h2>
          <p class="paragraph">
            Hi {clean_name}, we have received your <strong>{clean_type}</strong> request for order <strong>#{clean_order}</strong>.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Request Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Request ID:</strong> #{return_id}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Item:</strong> {clean_product}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Type:</strong> {clean_type}</p>
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Status:</strong> <span class="badge badge-info">PENDING REVIEW</span></p>
          </div>
          <p class="paragraph">
            The merchant has been notified and will review your request shortly. You will receive an update once a decision has been made.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for shopping with MarketHub!
          </p>
        """,
    )

    text_body = f"""MarketHub {type_title} Request Received

Hi {customer_name},

We have received your {request_type.upper()} request for order #{order_number}.

Details:
- Request ID: #{return_id}
- Item: {product_name}
- Request Type: {request_type.upper()}
- Status: PENDING REVIEW

The merchant has been notified and will review your request. We will email you with updates as your request progresses.

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 10. Seller Return Review Update (Accepted / Rejected)
# =============================================================================

def build_return_status_update_email(
    customer_name: str,
    order_number: str,
    product_name: str,
    status: str,
    seller_notes: str | None = None,
) -> EmailContent:
    """Notify buyer when a merchant accepts or rejects their return request."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order = html.escape(str(order_number).strip())
    clean_product = html.escape(str(product_name).strip())
    clean_notes = html.escape((seller_notes or "").strip())

    is_accepted = (status.upper() == "ACCEPTED")

    if is_accepted:
        subject = f"Return Request Accepted: #{order_number} — MarketHub"
        preheader = f"Your return request for {product_name} has been accepted by the merchant."
        badge = '<span class="badge badge-approved">ACCEPTED</span>'
        status_message = "Your return request has been accepted. Reverse pickup will be coordinated shortly."
    else:
        subject = f"Return Request Update: #{order_number} — MarketHub"
        preheader = f"Your return request for {product_name} has been reviewed."
        badge = '<span class="badge badge-rejected">REJECTED</span>'
        status_message = "Your return request was reviewed by the merchant and could not be accepted at this time."

    notes_html = ""
    if clean_notes:
        notes_html = f'<p style="margin: 6px 0 0 0; font-size: 14px; color: #334155;"><strong>Merchant Notes:</strong> {clean_notes}</p>'

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Return Request Update</h2>
          <p class="paragraph">
            Hi {clean_name}, the merchant has reviewed your return request for <strong>{clean_product}</strong> (Order #{clean_order}).
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Decision Overview</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Status:</strong> {badge}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;">{status_message}</p>
            {notes_html}
          </div>
          <p class="paragraph" style="margin-bottom: 0;">
            If you have questions or require further assistance, please contact MarketHub Customer Support.
          </p>
        """,
    )

    notes_text = f"\nMerchant Notes: {seller_notes}" if seller_notes else ""
    text_body = f"""MarketHub Return Request Update

Hi {customer_name},

Your return request for "{product_name}" (Order #{order_number}) has been updated:

Status: {status.upper()}
{status_message}{notes_text}

If you have questions, please reach out to MarketHub Customer Support.

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 11. Return Inspection Result Notification
# =============================================================================

def build_return_inspection_email(
    customer_name: str,
    order_number: str,
    product_name: str,
    passed: bool,
    notes: str | None = None,
) -> EmailContent:
    """Notify buyer of item verification outcome upon return receipt by the merchant."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order = html.escape(str(order_number).strip())
    clean_product = html.escape(str(product_name).strip())
    clean_notes = html.escape((notes or "").strip())

    if passed:
        subject = f"Return Inspection Passed: #{order_number} — MarketHub"
        preheader = f"Verification passed for returned item: {product_name}."
        badge = '<span class="badge badge-approved">VERIFIED</span>'
        summary = "The returned product was received and successfully passed physical inspection."
        next_step = "Any associated refund or replacement dispatch will now proceed."
    else:
        subject = f"Return Inspection Notice: #{order_number} — MarketHub"
        preheader = f"Verification update for returned item: {product_name}."
        badge = '<span class="badge badge-rejected">FAILED INSPECTION</span>'
        summary = "The returned product did not pass merchant inspection standards."
        next_step = "Please contact our customer support team for details regarding this decision."

    notes_html = ""
    if clean_notes:
        notes_html = f'<p style="margin: 6px 0 0 0; font-size: 14px; color: #334155;"><strong>Inspection Notes:</strong> {clean_notes}</p>'

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Return Inspection Update</h2>
          <p class="paragraph">
            Hi {clean_name}, the merchant has completed inspection of the returned item <strong>{clean_product}</strong> (Order #{clean_order}).
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Inspection Outcome</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Result:</strong> {badge}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;">{summary}</p>
            {notes_html}
          </div>
          <p class="paragraph" style="margin-bottom: 0;">
            {next_step}
          </p>
        """,
    )

    notes_text = f"\nNotes: {notes}" if notes else ""
    text_body = f"""MarketHub Return Inspection Notice

Hi {customer_name},

Inspection update for returned item "{product_name}" (Order #{order_number}):

Result: {'PASSED' if passed else 'FAILED'}
{summary}{notes_text}

{next_step}

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 12. Admin Refund Status Update (Approved, Processed, Rejected)
# =============================================================================

def build_refund_status_email(
    customer_name: str,
    order_number: str,
    refund_amount: Any,
    status: str,
    notes: str | None = None,
) -> EmailContent:
    """Notify buyer regarding refund authorization, payout completion, or rejection."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order = html.escape(str(order_number).strip())
    clean_status = status.upper().strip()
    formatted_amount = _format_currency(refund_amount)
    clean_notes = html.escape((notes or "").strip())

    if clean_status == "PROCESSED":
        subject = f"Refund Completed: #{order_number} — MarketHub"
        preheader = f"Your refund of {formatted_amount} for order #{order_number} has been processed."
        badge = '<span class="badge badge-approved">PROCESSED</span>'
        headline = "Your Refund Has Been Processed"
        status_desc = f"Your refund of <strong>{formatted_amount}</strong> has been successfully processed and transferred to your account / payment provider."
    elif clean_status == "APPROVED":
        subject = f"Refund Approved: #{order_number} — MarketHub"
        preheader = f"Your refund of {formatted_amount} for order #{order_number} has been approved."
        badge = '<span class="badge badge-info">APPROVED</span>'
        headline = "Your Refund Has Been Approved"
        status_desc = f"Your refund of <strong>{formatted_amount}</strong> has been approved by MarketHub administration and queued for payment processing."
    elif clean_status == "REJECTED":
        subject = f"Refund Request Update: #{order_number} — MarketHub"
        preheader = f"Important update regarding your refund request for order #{order_number}."
        badge = '<span class="badge badge-rejected">REJECTED</span>'
        headline = "Refund Request Update"
        status_desc = f"Your refund request for <strong>{formatted_amount}</strong> on order #{clean_order} could not be approved at this time."
    else:
        subject = f"Refund Status Update: #{order_number} — MarketHub"
        preheader = f"Update on your refund for order #{order_number}."
        badge = f'<span class="badge badge-info">{clean_status}</span>'
        headline = "Refund Status Update"
        status_desc = f"The status of your refund ({formatted_amount}) for order #{clean_order} is now {clean_status}."

    notes_html = ""
    if clean_notes:
        notes_html = f'<p style="margin: 6px 0 0 0; font-size: 14px; color: #334155;"><strong>Notes:</strong> {clean_notes}</p>'

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">{headline}</h2>
          <p class="paragraph">
            Hi {clean_name}, here is an update regarding your refund request for order <strong>#{clean_order}</strong>.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Refund Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Order Number:</strong> #{clean_order}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Refund Amount:</strong> {formatted_amount}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Status:</strong> {badge}</p>
            <p style="margin: 6px 0 0 0; font-size: 14px; color: #334155;">{status_desc}</p>
            {notes_html}
          </div>
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for your patience and for choosing MarketHub.
          </p>
        """,
    )

    notes_text = f"\nNotes: {notes}" if notes else ""
    text_body = f"""MarketHub Refund Status Update

Hi {customer_name},

Update for your refund on Order #{order_number}:

Amount: {formatted_amount}
Status: {clean_status}

{status_desc}{notes_text}

If you have questions, please contact MarketHub Customer Support.

The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 13. Seller Application Submitted
# =============================================================================

def build_seller_application_submitted_email(
    applicant_name: str,
    shop_name: str,
    application_id: int | str,
    business_email: str | None = None,
) -> EmailContent:
    """Notify applicant that their boutique seller application has been received and is under review."""
    clean_name = html.escape(applicant_name.strip() or "Valued Merchant")
    clean_shop = html.escape(shop_name.strip() or "Your Store")
    clean_ref = html.escape(str(application_id).strip())
    clean_biz_email = html.escape(business_email.strip()) if business_email else ""

    subject = f"MarketHub — Seller Application Received: {clean_shop}"
    preheader = f"Thank you {clean_name}! We've received your application for \"{clean_shop}\"."

    biz_email_row = f'<p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Business Email:</strong> {clean_biz_email}</p>' if clean_biz_email else ""

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Application Received!</h2>
          <p class="paragraph">
            Hi {clean_name}, thank you for applying to sell on MarketHub! We have successfully received your boutique merchant application for <strong>"{clean_shop}"</strong>.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Application Details</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Application Reference:</strong> #{clean_ref}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Shop Name:</strong> {clean_shop}</p>
            {biz_email_row}
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Status:</strong> <span class="badge badge-pending">UNDER REVIEW</span></p>
          </div>
          <p class="paragraph">
            Our curation team reviews all seller applications to ensure high marketplace quality and brand alignment. Reviews typically take 1 to 2 business days.
          </p>
          <p class="paragraph">
            You will receive an email update as soon as your application is reviewed. You can also monitor your live status at any time in your MarketHub account.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for your interest in joining the MarketHub merchant community!
          </p>
        """,
    )

    biz_email_text = f"\nBusiness Email: {business_email}" if business_email else ""
    text_body = f"""MarketHub — Seller Application Received

Hi {applicant_name},

Thank you for applying to sell on MarketHub! We have received your boutique merchant application for "{shop_name}".

Application Reference: #{application_id}
Shop Name: {shop_name}{biz_email_text}
Status: UNDER REVIEW

Our curation team reviews each application within 1 to 2 business days. You will receive an email notification as soon as a review decision is reached.

Thank you for choosing MarketHub!
— The MarketHub Merchant Curation Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 14. Order Delivered Confirmation
# =============================================================================

def build_order_delivered_email(
    customer_name: str,
    order_number: str,
    item_name: str,
    delivery_date: str | None = None,
    carrier_name: str | None = None,
    tracking_number: str | None = None,
) -> EmailContent:
    """Notify buyer that their order/package has been successfully delivered."""
    clean_name = html.escape(customer_name.strip() or "Valued Customer")
    clean_order_no = html.escape(order_number.strip())
    clean_item = html.escape(item_name.strip())
    clean_carrier = html.escape(carrier_name.strip() or "Courier") if carrier_name else ""
    clean_tracking = html.escape(tracking_number.strip()) if tracking_number else ""
    clean_date = html.escape(delivery_date.strip()) if delivery_date else "Today"

    subject = f"Delivered: Your MarketHub Order #{clean_order_no} has arrived!"
    preheader = f"Great news! Your package for order #{clean_order_no} ({clean_item}) has been delivered."

    carrier_row = f'<p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Carrier:</strong> {clean_carrier}</p>' if clean_carrier else ""
    tracking_row = f'<p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Tracking Number:</strong> {clean_tracking}</p>' if clean_tracking else ""

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Your package has arrived!</h2>
          <p class="paragraph">
            Hi {clean_name}, your item from order <strong>#{clean_order_no}</strong> has been marked as delivered.
          </p>
          <div class="info-box" style="border-left: 4px solid #16a34a;">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Delivery Summary</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Item:</strong> {clean_item}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Delivery Date:</strong> {clean_date}</p>
            {carrier_row}
            {tracking_row}
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Status:</strong> <span class="badge badge-delivered">DELIVERED</span></p>
          </div>
          <p class="paragraph">
            We hope you love your new purchase! If you have any questions or need assistance, our support team is always here to help.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            Thank you for shopping with MarketHub!
          </p>
        """,
    )

    carrier_text = f"\nCarrier: {carrier_name}" if carrier_name else ""
    tracking_text = f"\nTracking Number: {tracking_number}" if tracking_number else ""
    text_body = f"""MarketHub Delivery Notification

Hi {customer_name},

Your item from order #{order_number} has been delivered!

Item: {item_name}
Delivery Date: {clean_date}{carrier_text}{tracking_text}
Status: DELIVERED

We hope you enjoy your purchase! If you need support or wish to request a return, please visit MarketHub.

Thank you for choosing MarketHub!
— The MarketHub Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 15. Support Query Acknowledgment
# =============================================================================

def build_support_query_acknowledgment_email(
    customer_name: str,
    ticket_reference: str | int,
    subject_text: str,
    message_snippet: str | None = None,
) -> EmailContent:
    """Send automatic acknowledgment when a customer submits a new support query."""
    clean_name = html.escape(customer_name.strip() or "Customer")
    clean_ref = html.escape(str(ticket_reference).strip())
    clean_subj = html.escape(subject_text.strip() or "General Inquiry")
    clean_msg = html.escape(message_snippet.strip()[:200]) if message_snippet else ""

    subject = f"[Ticket #{clean_ref}] We've Received Your Support Request — MarketHub"
    preheader = f"Hi {clean_name}, we've received your inquiry regarding \"{clean_subj}\"."

    snippet_html = f'<p style="margin: 6px 0 0 0; font-size: 13px; color: #64748b; font-style: italic;">"{clean_msg}"</p>' if clean_msg else ""

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">We've Received Your Request</h2>
          <p class="paragraph">
            Hi {clean_name}, thank you for contacting MarketHub Customer Support. We have received your ticket and assigned it to our support team.
          </p>
          <div class="info-box">
            <p style="margin: 0 0 6px 0; font-size: 13px; font-weight: 700; color: #0f172a; text-transform: uppercase;">Ticket Overview</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Ticket Reference:</strong> #{clean_ref}</p>
            <p style="margin: 0 0 4px 0; font-size: 14px; color: #334155;"><strong>Subject:</strong> {clean_subj}</p>
            <p style="margin: 0; font-size: 14px; color: #334155;"><strong>Status:</strong> <span class="badge badge-pending">OPEN</span></p>
            {snippet_html}
          </div>
          <p class="paragraph">
            A customer support representative will review your inquiry and respond as soon as possible, typically within 24 business hours.
          </p>
          <p class="paragraph" style="margin-bottom: 0;">
            Please retain your ticket reference number <strong>#{clean_ref}</strong> for any future correspondence regarding this matter.
          </p>
        """,
    )

    msg_text = f"\nYour Message:\n\"{message_snippet}\"\n" if message_snippet else ""
    text_body = f"""MarketHub Support Ticket Confirmation

Hi {customer_name},

We have received your support inquiry. A member of our support team will review it and reply as soon as possible.

Ticket Reference: #{ticket_reference}
Subject: {subject_text}
Status: OPEN{msg_text}
Please keep this reference number for any follow-up questions.

Best regards,
MarketHub Customer Support Team
"""
    return EmailContent(subject, html_body, text_body)



# =============================================================================
# 16. Password Reset Instructions
# =============================================================================

def build_password_reset_email(
    user_name: str,
    reset_url: str,
    expire_minutes: int = 15,
) -> EmailContent:
    """Send secure password reset link to user."""
    clean_name = html.escape(user_name.strip() or "MarketHub User")
    clean_url = html.escape(reset_url.strip())

    subject = "Reset Your MarketHub Password"
    preheader = f"Password reset instructions for {clean_name}."

    html_body = _wrap_email_layout(
        title=subject,
        preheader=preheader,
        content_html=f"""
          <h2 class="headline">Password Reset Request</h2>
          <p class="paragraph">
            Hi {clean_name}, we received a request to reset the password for your MarketHub account.
          </p>
          <p class="paragraph">
            To choose a new password, click the button below:
          </p>
          <p style="margin: 24px 0; text-align: center;">
            <a href="{clean_url}" class="btn" style="background-color: #2563eb; color: #ffffff; padding: 12px 28px; text-decoration: none; border-radius: 6px; font-weight: 600; display: inline-block;">Reset Password</a>
          </p>
          <div class="info-box" style="border-left: 4px solid #f59e0b;">
            <p style="margin: 0 0 4px 0; font-size: 13px; font-weight: 700; color: #92400e;">Security Notice</p>
            <p style="margin: 0 0 4px 0; font-size: 13px; color: #334155;">This link is single-use and will expire in <strong>{expire_minutes} minutes</strong>.</p>
            <p style="margin: 0; font-size: 13px; color: #334155;">If you did not request a password reset, you can safely ignore this email. Your password will remain unchanged.</p>
          </div>
          <p class="paragraph" style="font-size: 12px; color: #64748b; margin-top: 20px; margin-bottom: 0;">
            If the button doesn't work, copy and paste this URL into your browser:<br>
            <a href="{clean_url}" style="color: #2563eb; word-break: break-all;">{clean_url}</a>
          </p>
        """,
    )

    text_body = f"""Reset Your MarketHub Password

Hi {user_name},

We received a request to reset your MarketHub account password.

To reset your password, visit the link below:
{reset_url}

This link is single-use and expires in {expire_minutes} minutes.

If you did not request this reset, you can safely ignore this email; your account remains secure.

Best regards,
The MarketHub Security Team
"""
    return EmailContent(subject, html_body, text_body)


def build_verification_code_email(
    user_name: str,
    code: str,
    purpose: str = "Email Verification",
    expire_minutes: int = 15,
) -> EmailContent:
    """Branded transaction email containing a one-time verification code/OTP."""
    clean_name = html.escape(user_name or "Valued Member")
    clean_code = html.escape(str(code).strip())
    clean_purpose = html.escape(purpose)
    subject = f"Your MarketHub Verification Code: {clean_code}"

    html_body = _wrap_email_layout(
        title=f"MarketHub {clean_purpose}",
        preheader=f"Your verification code is {clean_code}. Valid for {expire_minutes} minutes.",
        content_html=f"""
          <h2 style="margin: 0 0 16px 0; font-size: 20px; font-weight: 700; color: #0f172a;">{clean_purpose}</h2>
          <p class="paragraph">
            Hi <strong>{clean_name}</strong>,
          </p>
          <p class="paragraph">
            We received a request regarding your MarketHub account. Please use the following one-time verification code to continue:
          </p>
          <div style="margin: 28px 0; text-align: center;">
            <div style="display: inline-block; background-color: #f1f5f9; border: 2px dashed #94a3b8; border-radius: 8px; padding: 16px 36px;">
              <span style="font-family: 'Courier New', Courier, monospace; font-size: 32px; font-weight: 800; letter-spacing: 6px; color: #0f172a;">{clean_code}</span>
            </div>
          </div>
          <div class="info-box" style="border-left: 4px solid #f59e0b;">
            <p style="margin: 0 0 4px 0; font-size: 13px; font-weight: 700; color: #92400e;">Security Notice</p>
            <p style="margin: 0 0 4px 0; font-size: 13px; color: #334155;">This verification code will expire in <strong>{expire_minutes} minutes</strong>.</p>
            <p style="margin: 0; font-size: 13px; color: #334155;">Never share this code with anyone. MarketHub support will never ask for your verification code.</p>
          </div>
        """,
    )

    text_body = f"""MarketHub {purpose}

Hi {user_name},

Your one-time verification code is: {clean_code}

This code will expire in {expire_minutes} minutes.

If you did not make this request, please secure your account immediately.

Best regards,
The MarketHub Security Team
"""
    return EmailContent(subject, html_body, text_body)

