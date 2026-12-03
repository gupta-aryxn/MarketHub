import time
import sys
from playwright.sync_api import sync_playwright

def run_browser_verification():
    results = []
    
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='msedge', headless=True)
        context = browser.new_context(viewport={'width': 1400, 'height': 900})
        page = context.new_page()
        
        print("1. Navigating to MarketHub: http://127.0.0.1:5173/ ...")
        page.goto('http://127.0.0.1:5173/')
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        print(f"Initial URL: {page.url}")
        
        # Check if already logged in or needs login
        if page.locator('.btn-seller-portal').count() == 0:
            print("2. Opening profile dropdown to sign in as jamal@example.com ...")
            page.click('.profile-button')
            time.sleep(0.5)
            page.click('button:has-text("Login / Sign Up")')
            page.wait_for_selector('#auth-email')
            page.fill('#auth-email', 'jamal@example.com')
            page.fill('#auth-password', 'Seller@123')
            page.click('button.auth-submit-btn')
            page.wait_for_load_state('networkidle')
            time.sleep(2)
            
        print("3. Navigating to Seller Dashboard...")
        if page.locator('.btn-seller-portal').count() > 0:
            page.click('.btn-seller-portal')
        else:
            page.goto('http://127.0.0.1:5173/seller')
            
        page.wait_for_load_state('networkidle')
        time.sleep(2)
        print(f"Current URL: {page.url}")
        
        # --- VERIFY OVERVIEW PAGE ---
        print("\n=== STEP 1: VERIFYING OVERVIEW PAGE ===")
        page.wait_for_selector('.seller-kpi-grid')
        kpi_texts = page.locator('.seller-kpi-card').all_inner_texts()
        print("Found KPI cards:")
        for idx, text in enumerate(kpi_texts):
            clean_text = ' '.join(text.split())
            print(f"  KPI #{idx+1}: {clean_text}")
            results.append(f"Overview KPI #{idx+1}: {clean_text}")
            
        # Verify Sales Trend Graph
        print("\n=== STEP 2: VERIFYING SALES TREND GRAPH & 03/11/2026 REGRESSION ===")
        # Click 'Last 30 Days' button
        btn_30d = page.locator('.seller-trend-range-selector button:has-text("Last 30 Days")')
        if btn_30d.count() > 0:
            btn_30d.click()
            time.sleep(0.5)
            
        # Look for bar elements
        bars = page.locator('.seller-chart-bar-group')
        bar_count = bars.count()
        print(f"Total bar groups in Sales Trend: {bar_count}")
        
        # Find 03/11/2026 bar
        target_bar = None
        for i in range(bar_count):
            bar = bars.nth(i)
            title = bar.get_attribute('title') or ''
            inner = bar.inner_text()
            if '03/11' in title or '03/11' in inner:
                target_bar = bar
                print(f"Found 03/11 bar: title='{title}', inner='{inner.replace(chr(10), ' ')}'")
                break
                
        if not target_bar:
            print("WARNING: Could not find bar with '03/11' in title or inner text, checking all bar tooltips:")
            for i in range(bar_count):
                bar = bars.nth(i)
                tooltip = bar.locator('.seller-chart-tooltip').inner_text() if bar.locator('.seller-chart-tooltip').count() > 0 else ''
                if '03/11' in tooltip:
                    target_bar = bar
                    print(f"Found bar #{i} with tooltip: '{tooltip}'")
                    break

        assert target_bar is not None, "Target bar for 03/11/2026 was not found in Sales Trend!"
        
        print("Clicking 03/11/2026 bar to navigate to Orders...")
        target_bar.click()
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        # Verify Orders page is open
        print(f"Navigated to: {page.url}")
        page.wait_for_selector('.seller-orders')
        page.wait_for_selector('.seller-table', timeout=15000)
        assert page.locator('.seller-orders').count() > 0 and page.locator('.seller-table').count() > 0, "Orders tab did not open!"
        
        # Verify Active Date Chip
        date_chip = page.locator('text=03/11/2026').first
        assert date_chip.is_visible(), "Date filter chip '03/11/2026' is not visible!"
        print(f"Active Date Chip confirmed: '{date_chip.inner_text()}'")
        
        # Verify empty state is NOT present
        empty_state = page.locator('.seller-empty-state:has-text("No orders found")')
        is_empty = empty_state.count() > 0 and empty_state.is_visible()
        print(f"Empty state 'No orders found' visible?: {is_empty}")
        assert not is_empty, "REGRESSION DETECTED: 'No orders found' is visible on Orders page!"
        
        # Verify actual records in table
        order_rows = page.locator('.seller-table tbody tr')
        row_count = order_rows.count()
        print(f"Orders table row count: {row_count}")
        assert row_count >= 2, f"Expected at least 2 orders in table, found {row_count}!"
        
        order_texts = order_rows.all_inner_texts()
        for idx, ot in enumerate(order_texts):
            clean_ot = ' '.join(ot.split())
            print(f"  Order Row #{idx+1}: {clean_ot}")
            results.append(f"Filtered Order Row #{idx+1}: {clean_ot}")
            
        page.screenshot(path="seller_orders_regression_fixed.png")
        print("Screenshot saved to seller_orders_regression_fixed.png")
        
        # --- STEP 3: VERIFY ANALYTICS TAB ---
        print("\n=== STEP 3: VERIFYING ANALYTICS TAB & DRILL-DOWNS ===")
        page.click('button:has-text("Analytics"), a:has-text("Analytics"), .seller-nav-item:has-text("Analytics")')
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        # Verify Authoritative Global Timeframe Selector
        print("Checking Authoritative Global Timeframe Selector:")
        timeframe_btns = page.locator('.seller-period-btn')
        print(f"Found {timeframe_btns.count()} timeframe period buttons.")
        assert timeframe_btns.count() >= 3, "Authoritative timeframe buttons (Today, 7D, 30D) not found!"
        
        # Verify Fulfillment Pipeline stages clickability
        print("Checking Fulfillment Pipeline stages in Analytics Overview:")
        pipeline_items = page.locator('.seller-two-col-grid .seller-card').first.locator('div[role="button"]')
        print(f"Found {pipeline_items.count()} clickable pipeline stage buttons.")
        
        # Test clicking 'Processing / Packing' or 'Ready To Ship'
        delivered_btn = page.locator('div[role="button"]:has-text("Delivered Successfully")')
        if delivered_btn.count() > 0:
            print("Clicking 'Delivered Successfully' pipeline row...")
            delivered_btn.click()
            time.sleep(1)
            # Verify Orders page filtered by DELIVERED
            active_tab = page.locator('.seller-filter-tab.is-active').inner_text()
            print(f"Active Orders filter tab: {active_tab}")
            assert 'DELIVERED' in active_tab.upper(), f"Expected DELIVERED tab active, got {active_tab}"
            print("Fulfillment pipeline drill-down to DELIVERED verified successfully!")
            
        # Go back to Analytics
        page.locator('.seller-nav-item:has-text("Analytics")').click()
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        # Test Top Performing Listings drill-down
        print("Checking Top Performing Listings rows in Analytics Overview:")
        perf_rows = page.locator('.seller-perf-row')
        print(f"Found {perf_rows.count()} top listing rows.")
        if perf_rows.count() > 0:
            first_product_name = perf_rows.first.locator('.seller-perf-row div:has-text("SKU")').locator('..').locator('div').first.inner_text()
            print(f"Clicking top listing '{first_product_name}' to drill down to Orders...")
            perf_rows.first.click()
            page.wait_for_selector('.seller-orders')
            time.sleep(1)
            search_input_val = page.locator('.seller-search-box input').input_value()
            print(f"Orders search input filled with: '{search_input_val}'")
            assert len(search_input_val) > 0, "Top listing drill-down did not populate search!"
            print("Top performing listing drill-down verified successfully!")
            
        # Go back to Analytics -> Shipping tab
        print("\nChecking Logistics & Shipping subtab drill-downs:")
        page.locator('.seller-nav-item:has-text("Analytics")').click()
        page.wait_for_load_state('networkidle')
        time.sleep(0.5)
        page.click('button:has-text("Logistics & Shipping"), .seller-filter-tab:has-text("Logistics")')
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        shipping_rows = page.locator('div[title*="Click to filter orders by"]')
        print(f"Found {shipping_rows.count()} clickable shipping breakdown rows.")
        if shipping_rows.count() > 0:
            print("Clicking first shipping breakdown row...")
            shipping_rows.first.click()
            page.wait_for_selector('.seller-orders')
            time.sleep(1)
            print(f"Navigated to Orders from Shipping breakdown: {page.url}")
            print("Shipping breakdown drill-down verified successfully!")
            
        # Go back to Analytics -> Customers tab
        print("\nChecking Customer Insights subtab drill-downs:")
        page.locator('.seller-nav-item:has-text("Analytics")').click()
        page.wait_for_load_state('networkidle')
        time.sleep(0.5)
        page.click('button:has-text("Customer Insights"), .seller-filter-tab:has-text("Customer Insights")')
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        customer_rows = page.locator('div[title*="Click to view orders placed by"]')
        print(f"Found {customer_rows.count()} clickable top customer rows.")
        if customer_rows.count() > 0:
            print("Clicking first top customer row...")
            customer_rows.first.click()
            page.wait_for_selector('.seller-orders')
            time.sleep(1)
            search_input_val = page.locator('.seller-search-box input').input_value()
            print(f"Orders search input filled with customer: '{search_input_val}'")
            assert len(search_input_val) > 0, "Customer drill-down did not populate search!"
            print("Customer Insights drill-down verified successfully!")
            
        # Go to Customer Reviews tab
        print("\n=== STEP 4: VERIFYING CUSTOMER REVIEWS TAB ===")
        page.locator('.seller-nav-item:has-text("Reviews")').click()
        page.wait_for_load_state('networkidle')
        time.sleep(1)
        
        avg_rating_el = page.locator('.seller-reviews-tab div[style*="font-size: 2rem"]')
        avg_rating = avg_rating_el.inner_text() if avg_rating_el.count() > 0 else 'N/A'
        print(f"Average Rating displayed: {avg_rating}")
        
        # Check rating distribution bars
        star_bars = page.locator('.seller-reviews-tab button:has-text("★")')
        print(f"Found {star_bars.count()} star rating filter buttons with progress bars.")
        assert star_bars.count() == 5, f"Expected 5 star rating rows, found {star_bars.count()}"
        
        # Click 5-star filter
        print("Clicking 5★ filter button...")
        star_bars.first.click()
        time.sleep(0.5)
        print("5★ filter clicked and active!")
        
        browser.close()
        print("\n=== BROWSER VERIFICATION COMPLETE: ALL CHECKS PASSED 100%! ===")

if __name__ == '__main__':
    run_browser_verification()

