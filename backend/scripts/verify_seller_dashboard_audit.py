import time
import os
import sys
from playwright.sync_api import sync_playwright

SCREENSHOT_DIR = os.path.join(os.path.dirname(__file__), '..', '..', 'infrastructure', 'scratch', 'screenshots')
os.makedirs(SCREENSHOT_DIR, exist_ok=True)

def run_test():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        context = browser.new_context(viewport={'width': 1440, 'height': 900})
        page = context.new_page()

        print("--- 1. Navigating to MarketHub ---")
        page.goto('http://127.0.0.1:5173/')
        page.wait_for_load_state('networkidle')
        time.sleep(1)

        # Log in as jamal@example.com
        if page.locator('.btn-seller-portal').count() == 0:
            print("Logging in as jamal@example.com...")
            page.click('.profile-button')
            time.sleep(0.5)
            page.click('button:has-text("Login / Sign Up")')
            page.wait_for_selector('#auth-email')
            page.fill('#auth-email', 'jamal@example.com')
            page.fill('#auth-password', 'Seller@123')
            page.click('button.auth-submit-btn')
            page.wait_for_load_state('networkidle')
            time.sleep(1.5)

        # Navigate to Seller Dashboard
        if page.locator('.btn-seller-portal').count() > 0:
            page.click('.btn-seller-portal')
        else:
            page.goto('http://127.0.0.1:5173/seller')
        page.wait_for_load_state('networkidle')
        time.sleep(1.5)

        print("\n=== STEP 1: OVERVIEW SALES TREND DRILLDOWN ===")
        page.wait_for_selector('.seller-card-title:has-text("Sales Trend")')
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '01_overview_sales_trend.png'))
        
        # Hover over 03/11 bar to check tooltip
        bars = page.locator('.seller-bar-chart .seller-chart-bar-group')
        bar_count = bars.count()
        target_sales_bar = None
        for i in range(bar_count):
            bar = bars.nth(i)
            title = bar.get_attribute('title') or ''
            if '03/11' in title or '2026-11-03' in title:
                target_sales_bar = bar
                break

        assert target_sales_bar is not None, "Could not find 03/11/2026 bar in Overview Sales Trend!"
        target_sales_bar.hover()
        time.sleep(0.5)
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '02_overview_tooltip_hover.png'))

        print("Clicking 03/11/2026 Gross Sales bar in Overview...")
        target_sales_bar.click()
        page.wait_for_load_state('networkidle')
        time.sleep(1)

        # Verify Landing on Orders: Contributing Orders tab selected
        page.wait_for_selector('.seller-orders')
        active_tab_el = page.locator('.seller-filter-tab.is-active')
        active_tab_name = active_tab_el.inner_text().strip()
        print(f"Active Tab after Sales Trend click: '{active_tab_name}'")
        assert 'CONTRIBUTING' in active_tab_name.upper(), f"Expected Contributing Orders tab active, got {active_tab_name}"

        # Verify Date Picker inputs have 2026-11-03
        start_date_val = page.locator('#seller-order-start-date').input_value()
        end_date_val = page.locator('#seller-order-end-date').input_value()
        print(f"Date Picker Inputs: {start_date_val} to {end_date_val}")
        assert start_date_val == '2026-11-03' and end_date_val == '2026-11-03', "Date inputs not synced to 2026-11-03!"

        # Verify table rows
        rows = page.locator('.seller-table tbody tr')
        print(f"Contributing Orders count: {rows.count()}")
        assert rows.count() == 2, f"Expected 2 contributing orders, got {rows.count()}"
        order_texts = rows.all_inner_texts()
        for idx, ot in enumerate(order_texts):
            clean = ' '.join(ot.split())
            print(f"  Row {idx+1}: {clean}")
            assert 'CANCELLED' not in clean.upper(), "Cancelled order found in contributing orders!"
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '03_contributing_orders_drilldown.png'))

        print("\n=== STEP 2: CONTRIBUTING ORDERS TAB PRESERVATION ACROSS STATUS TABS ===")
        # Switch to Delivered
        print("Clicking 'Delivered' tab...")
        page.click('.seller-filter-tab:has-text("Delivered")')
        time.sleep(0.5)
        active_tab_name = page.locator('.seller-filter-tab.is-active').inner_text().strip()
        print(f"Active Tab: '{active_tab_name}'")
        assert 'DELIVERED' in active_tab_name.upper()
        # Verify Contributing Orders tab still exists!
        contrib_tab_count = page.locator('.seller-filter-tab:has-text("Contributing Orders")').count()
        print(f"Contributing Orders tab still present?: {contrib_tab_count > 0}")
        assert contrib_tab_count > 0, "Contributing Orders tab vanished after clicking Delivered!"
        assert page.locator('#seller-order-start-date').input_value() == '2026-11-03', "Date context lost!"

        # Switch to Pending
        print("Clicking 'Pending' tab...")
        page.click('.seller-filter-tab:has-text("Pending")')
        time.sleep(0.5)
        assert page.locator('.seller-filter-tab:has-text("Contributing Orders")').count() > 0, "Contributing Orders tab vanished after clicking Pending!"
        assert page.locator('#seller-order-start-date').input_value() == '2026-11-03', "Date context lost!"

        # Switch back to Contributing Orders
        print("Clicking back to 'Contributing Orders' tab...")
        page.click('.seller-filter-tab:has-text("Contributing Orders")')
        time.sleep(0.5)
        active_tab_name = page.locator('.seller-filter-tab.is-active').inner_text().strip()
        print(f"Active Tab: '{active_tab_name}'")
        assert 'CONTRIBUTING' in active_tab_name.upper()
        rows = page.locator('.seller-table tbody tr')
        print(f"Restored Contributing Orders count: {rows.count()}")
        assert rows.count() == 2, f"Expected 2 restored contributing orders, got {rows.count()}"
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '04_contributing_tab_restored.png'))

        print("\n=== STEP 3: ANALYTICS ORDERS TREND DRILLDOWN ===")
        # Navigate to Analytics
        print("Navigating to Analytics tab...")
        page.click('.seller-nav-item:has-text("Analytics")')
        page.wait_for_load_state('networkidle')
        time.sleep(1)

        # Look for Orders Trend chart
        page.wait_for_selector('.seller-card-title:has-text("Orders Trend")')
        orders_card = page.locator('.seller-card:has(.seller-card-title:has-text("Orders Trend"))')
        orders_bars = orders_card.locator('.seller-chart-bar-group')
        print(f"Found {orders_bars.count()} bar groups in Analytics Orders Trend.")
        
        target_orders_bar = None
        for i in range(orders_bars.count()):
            bar = orders_bars.nth(i)
            title = bar.get_attribute('title') or ''
            if '03/11' in title or '2026-11-03' in title:
                target_orders_bar = bar
                print(f"Found Orders Trend 03/11 bar: '{title}'")
                break

        assert target_orders_bar is not None, "Could not find 03/11/2026 bar in Orders Trend!"
        target_orders_bar.hover()
        time.sleep(0.5)
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '05_analytics_orders_trend_hover.png'))

        print("Clicking Orders Trend 03/11 bar (2 delivered orders)...")
        target_orders_bar.click()
        page.wait_for_load_state('networkidle')
        time.sleep(1)

        # Verify Landing on Orders: Delivered tab must be active!
        page.wait_for_selector('.seller-orders')
        active_tab_name = page.locator('.seller-filter-tab.is-active').inner_text().strip()
        print(f"Active Tab after Orders Trend click: '{active_tab_name}'")
        assert 'DELIVERED' in active_tab_name.upper(), f"Expected Delivered tab active, got {active_tab_name}"
        assert 'ALL' not in active_tab_name.upper(), "CRITICAL FAILURE: Opened All Orders instead of Delivered!"

        # Verify Exactly 2 Delivered Orders shown, Exclude Cancelled
        rows = page.locator('.seller-table tbody tr')
        print(f"Delivered drilldown table row count: {rows.count()}")
        assert rows.count() == 2, f"Expected exactly 2 delivered orders, got {rows.count()}"
        order_texts = rows.all_inner_texts()
        for idx, ot in enumerate(order_texts):
            clean = ' '.join(ot.split())
            print(f"  Delivered Row {idx+1}: {clean}")
            assert 'DELIVERED' in clean.upper(), f"Order row is not DELIVERED: {clean}"
            assert 'CANCELLED' not in clean.upper(), f"Cancelled order leaked into delivered drilldown: {clean}"
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '06_orders_trend_delivered_drilldown.png'))

        print("\n=== STEP 4: DATE FILTER UI & RESET FILTERS ===")
        # Verify compact calendar-style inputs
        assert page.locator('#seller-order-start-date').count() == 1
        assert page.locator('#seller-order-end-date').count() == 1
        clear_btn = page.locator('.seller-date-clear-icon-btn')
        print(f"Date clear button present?: {clear_btn.count() > 0}")
        assert clear_btn.count() == 1

        # Click Reset Filters
        reset_btn = page.locator('.seller-reset-filters-btn')
        print("Clicking 'Reset Filters'...")
        reset_btn.click()
        time.sleep(0.5)
        active_tab_name = page.locator('.seller-filter-tab.is-active').inner_text().strip()
        print(f"Active Tab after reset: '{active_tab_name}'")
        assert 'ALL' in active_tab_name.upper()
        assert page.locator('#seller-order-start-date').input_value() == ''
        assert page.locator('#seller-order-end-date').input_value() == ''
        page.screenshot(path=os.path.join(SCREENSHOT_DIR, '07_filters_reset.png'))

        print("\n=== STEP 5: RESPONSIVE VIEWPORT CHECKS ===")
        viewports = [
            (1440, 900, 'desktop_1440px'),
            (1024, 768, 'tablet_1024px'),
            (768, 1024, 'tablet_768px'),
            (430, 932, 'mobile_430px'),
            (375, 667, 'mobile_375px'),
        ]

        for w, h, label in viewports:
            print(f"\nTesting viewport: {w}x{h} ({label})...")
            page.set_viewport_size({'width': w, 'height': h})
            time.sleep(0.5)

            # Check status tabs horizontal overflow & visibility
            tabs_el = page.locator('.seller-filter-tabs')
            scroll_width = tabs_el.evaluate('el => el.scrollWidth')
            client_width = tabs_el.evaluate('el => el.clientWidth')
            print(f"  Status Tabs: scrollWidth={scroll_width}, clientWidth={client_width}")
            assert client_width <= w, f"Tabs container exceeded viewport width {w}!"

            # Check table container
            table_container = page.locator('.seller-table-container')
            t_scroll = table_container.evaluate('el => el.scrollWidth')
            t_client = table_container.evaluate('el => el.clientWidth')
            print(f"  Table Container: scrollWidth={t_scroll}, clientWidth={t_client}")
            assert t_client <= w, f"Table container exceeded viewport width {w}!"

            page.screenshot(path=os.path.join(SCREENSHOT_DIR, f'08_{label}_orders.png'))

            # Go to Analytics and test chart card and tooltip
            page.click('.seller-nav-item:has-text("Analytics")') if w > 900 else page.goto('http://127.0.0.1:5173/seller')
            time.sleep(0.5)
            if w <= 900:
                # Open sidebar drawer on mobile
                hamburger = page.locator('.seller-mobile-toggle, button[aria-label="Toggle menu"], .seller-menu-btn')
                if hamburger.count() > 0 and hamburger.is_visible():
                    hamburger.click()
                    time.sleep(0.3)
                page.click('.seller-nav-item:has-text("Analytics")')
                time.sleep(0.5)

            # Hover first bar in chart
            first_bar = page.locator('.seller-chart-bar-group').first
            if first_bar.count() > 0:
                first_bar.hover()
                time.sleep(0.3)
            page.screenshot(path=os.path.join(SCREENSHOT_DIR, f'09_{label}_analytics_tooltip.png'))
            
            # Return to orders
            if w > 900:
                page.click('.seller-nav-item:has-text("Orders")')
            else:
                hamburger = page.locator('.seller-mobile-toggle, button[aria-label="Toggle menu"], .seller-menu-btn')
                if hamburger.count() > 0 and hamburger.is_visible():
                    hamburger.click()
                    time.sleep(0.3)
                page.click('.seller-nav-item:has-text("Orders")')
            time.sleep(0.5)

        browser.close()
        print("\n=======================================================")
        print("ALL BROWSER TESTS AND VIEWPORT VALIDATIONS COMPLETED!")
        print("=======================================================")

if __name__ == '__main__':
    run_test()
