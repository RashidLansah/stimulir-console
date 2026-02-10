/**
 * Lightpanda Xero Login Test
 * 
 * Tests if Lightpanda can handle Xero's React SPA login form.
 * Captures timeline + screenshots (no video).
 */

const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

// Configuration
const LIGHTPANDA_URL = process.env.LIGHTPANDA_URL || 'ws://localhost:9222';
const OUTPUT_DIR = process.env.OUTPUT_DIR || '/tmp/lightpanda-test';

// Ensure output directory exists
if (!fs.existsSync(OUTPUT_DIR)) {
  fs.mkdirSync(OUTPUT_DIR, { recursive: true });
}

async function testXeroLogin() {
  console.log('🚀 Starting Lightpanda Xero Login Test');
  console.log(`🔗 Connecting to: ${LIGHTPANDA_URL}`);
  
  const startTime = Date.now();
  const timeline = [];
  const screenshots = [];
  
  let browser = null;
  let page = null;
  
  try {
    // Step 1: Connect to Lightpanda
    console.log('\n📍 Step 1: Connect to Lightpanda');
    timeline.push({ 
      step: 1, 
      action: 'connect', 
      url: LIGHTPANDA_URL,
      timestamp: new Date().toISOString() 
    });
    
    browser = await chromium.connectOverCDP(LIGHTPANDA_URL);
    const context = await browser.newContext();
    page = await context.newPage();
    
    timeline[0].success = true;
    console.log('✅ Connected to Lightpanda');
    
    // Step 2: Navigate to Xero login
    console.log('\n📍 Step 2: Navigate to login.xero.com');
    timeline.push({ 
      step: 2, 
      action: 'navigate', 
      url: 'https://login.xero.com/',
      timestamp: new Date().toISOString() 
    });
    
    await page.goto('https://login.xero.com/', { 
      waitUntil: 'domcontentloaded',
      timeout: 15000 
    });
    
    // Capture screenshot after navigation
    const screenshot1 = await page.screenshot({ encoding: 'base64' });
    screenshots.push({ step: 2, data: screenshot1 });
    
    timeline[1].success = true;
    timeline[1].final_url = page.url();
    console.log(`✅ Navigated to: ${page.url()}`);
    
    // Step 3: Wait for page to stabilize (React SPA render time)
    console.log('\n📍 Step 3: Wait for React SPA to render');
    timeline.push({ 
      step: 3, 
      action: 'wait_for_render',
      wait_time_ms: 3000,
      timestamp: new Date().toISOString() 
    });
    
    await page.waitForTimeout(3000); // Wait for React to render
    
    timeline[2].success = true;
    console.log('✅ Waited 3 seconds for SPA render');
    
    // Step 4: Check if login form exists
    console.log('\n📍 Step 4: Check for login form');
    timeline.push({ 
      step: 4, 
      action: 'check_login_form',
      timestamp: new Date().toISOString() 
    });
    
    // Try multiple selectors for email field
    const emailSelectors = [
      'input[name="email"]',
      'input[type="email"]',
      'input[placeholder*="email" i]',
      'input[data-testid*="email" i]',
      '#email'
    ];
    
    let emailField = null;
    let foundSelector = null;
    
    for (const selector of emailSelectors) {
      try {
        const field = page.locator(selector).first();
        const isVisible = await field.isVisible({ timeout: 2000 }).catch(() => false);
        if (isVisible) {
          emailField = field;
          foundSelector = selector;
          break;
        }
      } catch (e) {
        // Continue to next selector
      }
    }
    
    // Capture screenshot of form check
    const screenshot2 = await page.screenshot({ encoding: 'base64' });
    screenshots.push({ step: 4, data: screenshot2 });
    
    timeline[3].success = !!emailField;
    timeline[3].form_found = !!emailField;
    timeline[3].selector_used = foundSelector;
    
    if (!emailField) {
      console.log('❌ Login form NOT found - Xero may require full Chrome');
      timeline[3].error = 'Login form not rendered';
      
      // Save screenshot for analysis
      fs.writeFileSync(
        path.join(OUTPUT_DIR, 'no-form-screenshot.png'),
        Buffer.from(screenshot2, 'base64')
      );
      
      return createResult(false, timeline, screenshots, startTime);
    }
    
    console.log('✅ Login form found!');
    console.log(`   Selector: ${foundSelector}`);
    
    // Step 5: Check for password field
    console.log('\n📍 Step 5: Check for password field');
    timeline.push({ 
      step: 5, 
      action: 'check_password_field',
      timestamp: new Date().toISOString() 
    });
    
    const passwordField = await page.locator('input[type="password"]').first();
    const hasPassword = await passwordField.isVisible({ timeout: 2000 }).catch(() => false);
    
    timeline[4].success = hasPassword;
    timeline[4].password_field_found = hasPassword;
    
    if (!hasPassword) {
      console.log('⚠️  Password field not found');
    } else {
      console.log('✅ Password field found');
    }
    
    // Step 6: Check for login button
    console.log('\n📍 Step 6: Check for login button');
    timeline.push({ 
      step: 6, 
      action: 'check_login_button',
      timestamp: new Date().toISOString() 
    });
    
    const loginButton = await page.locator('button[type="submit"], button:has-text("Log in"), button:has-text("Sign in")').first();
    const hasButton = await loginButton.isVisible({ timeout: 2000 }).catch(() => false);
    
    timeline[5].success = hasButton;
    timeline[5].login_button_found = hasButton;
    
    if (!hasButton) {
      console.log('⚠️  Login button not found');
    } else {
      console.log('✅ Login button found');
    }
    
    // Step 7: Check page title and basic structure
    console.log('\n📍 Step 7: Verify page structure');
    timeline.push({ 
      step: 7, 
      action: 'verify_structure',
      timestamp: new Date().toISOString() 
    });
    
    const title = await page.title();
    const html = await page.content();
    const hasXero = html.toLowerCase().includes('xero');
    const hasLogin = html.toLowerCase().includes('login');
    
    timeline[6].success = true;
    timeline[6].page_title = title;
    timeline[6].contains_xero = hasXero;
    timeline[6].contains_login = hasLogin;
    
    console.log(`   Page title: ${title}`);
    console.log(`   Contains 'xero': ${hasXero}`);
    console.log(`   Contains 'login': ${hasLogin}`);
    
    // Final screenshot
    const screenshot3 = await page.screenshot({ encoding: 'base64' });
    screenshots.push({ step: 7, data: screenshot3 });
    
    // Save final screenshot
    fs.writeFileSync(
      path.join(OUTPUT_DIR, 'final-screenshot.png'),
      Buffer.from(screenshot3, 'base64')
    );
    
    // Success determination
    const isSuccessful = emailField !== null;
    
    console.log('\n' + '='.repeat(50));
    if (isSuccessful) {
      console.log('✅ TEST PASSED: Lightpanda can render Xero login form');
    } else {
      console.log('❌ TEST FAILED: Xero login form not rendered');
    }
    console.log('='.repeat(50));
    
    return createResult(isSuccessful, timeline, screenshots, startTime);
    
  } catch (error) {
    console.error('\n❌ Test error:', error.message);
    
    timeline.push({
      step: 'error',
      action: 'exception',
      error: error.message,
      timestamp: new Date().toISOString()
    });
    
    return createResult(false, timeline, screenshots, startTime, error.message);
  } finally {
    if (browser) {
      await browser.close();
      console.log('\n🔌 Browser connection closed');
    }
  }
}

function createResult(success, timeline, screenshots, startTime, error = null) {
  const duration = Date.now() - startTime;
  
  const result = {
    success,
    duration_ms: duration,
    timeline,
    screenshots_count: screenshots.length,
    error,
    timestamp: new Date().toISOString()
  };
  
  // Save timeline to file
  const outputPath = path.join(OUTPUT_DIR, 'timeline.json');
  fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
  console.log(`\n💾 Timeline saved to: ${outputPath}`);
  
  // Save summary
  const summaryPath = path.join(OUTPUT_DIR, 'summary.txt');
  const summary = `
Lightpanda Xero Test Summary
============================
Success: ${success}
Duration: ${duration}ms
Steps executed: ${timeline.length}
Screenshots captured: ${screenshots.length}
Error: ${error || 'None'}

Recommendation: ${success 
  ? 'Lightpanda is viable for Xero automation' 
  : 'Fall back to Chrome headless for Xero tasks'}
`;
  fs.writeFileSync(summaryPath, summary);
  console.log(`💾 Summary saved to: ${summaryPath}`);
  
  return result;
}

// Run test
testXeroLogin().then(result => {
  console.log('\n📊 Final Result:');
  console.log(JSON.stringify(result, null, 2));
  process.exit(result.success ? 0 : 1);
}).catch(err => {
  console.error('Fatal error:', err);
  process.exit(1);
});
