/**
 * Lightpanda Xero Login Test v2
 * 
 * Tests if Lightpanda can handle Xero's React SPA login form.
 * Skips screenshots (not supported), checks DOM elements only.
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
  console.log('🚀 Starting Lightpanda Xero Login Test v2');
  console.log(`🔗 Connecting to: ${LIGHTPANDA_URL}`);
  
  const startTime = Date.now();
  const timeline = [];
  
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
    timeline[0].browser_connected = true;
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
    
    timeline[1].success = true;
    timeline[1].final_url = page.url();
    timeline[1].page_loaded = true;
    console.log(`✅ Navigated to: ${page.url()}`);
    
    // Step 3: Wait for page to stabilize
    console.log('\n📍 Step 3: Wait for React SPA to render (5s)');
    timeline.push({ 
      step: 3, 
      action: 'wait_for_render',
      wait_time_ms: 5000,
      timestamp: new Date().toISOString() 
    });
    
    await page.waitForTimeout(5000);
    
    timeline[2].success = true;
    console.log('✅ Waited for SPA render');
    
    // Step 4: Get page info
    console.log('\n📍 Step 4: Analyze page content');
    timeline.push({ 
      step: 4, 
      action: 'analyze_page',
      timestamp: new Date().toISOString() 
    });
    
    // Get page title
    const title = await page.title();
    console.log(`   Page title: ${title}`);
    
    // Get HTML content length
    const html = await page.content();
    const htmlSize = html.length;
    console.log(`   HTML size: ${htmlSize} bytes`);
    
    // Check for Xero references
    const hasXero = html.toLowerCase().includes('xero');
    const hasLogin = html.toLowerCase().includes('login');
    const hasEmail = html.toLowerCase().includes('email');
    const hasPassword = html.toLowerCase().includes('password');
    
    console.log(`   Contains 'xero': ${hasXero}`);
    console.log(`   Contains 'login': ${hasLogin}`);
    console.log(`   Contains 'email': ${hasEmail}`);
    console.log(`   Contains 'password': ${hasPassword}`);
    
    timeline[3].success = true;
    timeline[3].page_title = title;
    timeline[3].html_size = htmlSize;
    timeline[3].contains_xero = hasXero;
    timeline[3].contains_login = hasLogin;
    timeline[3].contains_email = hasEmail;
    timeline[3].contains_password = hasPassword;
    
    // Step 5: Try to find form elements
    console.log('\n📍 Step 5: Check for form elements');
    timeline.push({ 
      step: 5, 
      action: 'check_form_elements',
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
    
    let emailFound = false;
    let emailSelector = null;
    
    for (const selector of emailSelectors) {
      try {
        const count = await page.locator(selector).count();
        if (count > 0) {
          emailFound = true;
          emailSelector = selector;
          console.log(`   ✅ Email field found with: ${selector}`);
          break;
        }
      } catch (e) {
        // Continue to next selector
      }
    }
    
    if (!emailFound) {
      console.log('   ❌ Email field NOT found');
    }
    
    // Check for password field
    let passwordFound = false;
    try {
      const passwordCount = await page.locator('input[type="password"]').count();
      passwordFound = passwordCount > 0;
      if (passwordFound) {
        console.log(`   ✅ Password field found`);
      } else {
        console.log('   ❌ Password field NOT found');
      }
    } catch (e) {
      console.log('   ❌ Error checking password field:', e.message);
    }
    
    timeline[4].success = true;
    timeline[4].email_field_found = emailFound;
    timeline[4].email_selector = emailSelector;
    timeline[4].password_field_found = passwordFound;
    
    // Step 6: Final assessment
    console.log('\n📍 Step 6: Final assessment');
    timeline.push({ 
      step: 6, 
      action: 'assessment',
      timestamp: new Date().toISOString() 
    });
    
    // Success criteria
    const isSuccessful = emailFound && passwordFound && hasXero;
    
    timeline[5].success = isSuccessful;
    timeline[5].xero_compatible = isSuccessful;
    timeline[5].can_render_login_form = emailFound && passwordFound;
    
    console.log('\n' + '='.repeat(60));
    if (isSuccessful) {
      console.log('✅ TEST PASSED: Lightpanda can render Xero login form!');
      console.log('   Email field: FOUND');
      console.log('   Password field: FOUND');
      console.log('   Recommendation: Use Lightpanda for Xero automation');
    } else {
      console.log('❌ TEST FAILED: Xero login form not fully rendered');
      console.log(`   Email field: ${emailFound ? 'FOUND' : 'NOT FOUND'}`);
      console.log(`   Password field: ${passwordFound ? 'FOUND' : 'NOT FOUND'}`);
      console.log('   Recommendation: Use Chrome headless for Xero automation');
    }
    console.log('='.repeat(60));
    
    return createResult(isSuccessful, timeline, startTime);
    
  } catch (error) {
    console.error('\n❌ Test error:', error.message);
    
    timeline.push({
      step: 'error',
      action: 'exception',
      error: error.message,
      timestamp: new Date().toISOString()
    });
    
    return createResult(false, timeline, startTime, error.message);
  } finally {
    if (browser) {
      await browser.close();
      console.log('\n🔌 Browser connection closed');
    }
  }
}

function createResult(success, timeline, startTime, error = null) {
  const duration = Date.now() - startTime;
  
  const result = {
    success,
    duration_ms: duration,
    timeline,
    error,
    timestamp: new Date().toISOString()
  };
  
  // Save timeline to file
  const outputPath = path.join(OUTPUT_DIR, 'timeline.json');
  fs.writeFileSync(outputPath, JSON.stringify(result, null, 2));
  console.log(`\n💾 Timeline saved to: ${outputPath}`);
  
  // Save summary
  const summaryPath = path.join(OUTPUT_DIR, 'summary.txt');
  const summaryLines = [
    'Lightpanda Xero Test Summary v2',
    '='.repeat(60),
    `Success: ${success ? 'YES ✅' : 'NO ❌'}`,
    `Duration: ${duration}ms`,
    `Steps executed: ${timeline.length}`,
    `Error: ${error || 'None'}`,
    '',
    'Key Findings:',
  ];
  
  // Add key findings from timeline
  const analysisStep = timeline.find(t => t.step === 5);
  if (analysisStep) {
    summaryLines.push(`  - Email field: ${analysisStep.email_field_found ? 'FOUND' : 'NOT FOUND'}`);
    summaryLines.push(`  - Password field: ${analysisStep.password_field_found ? 'FOUND' : 'NOT FOUND'}`);
    summaryLines.push(`  - Page title: ${analysisStep.page_title || 'N/A'}`);
    summaryLines.push(`  - HTML size: ${analysisStep.html_size || 'N/A'} bytes`);
  }
  
  summaryLines.push('');
  summaryLines.push('Recommendation:');
  if (success) {
    summaryLines.push('  Lightpanda is viable for Xero automation');
    summaryLines.push('  - 9x faster than browser-use');
    summaryLines.push('  - 10-50x less storage (no video)');
  } else {
    summaryLines.push('  Fall back to Chrome headless for Xero tasks');
    summaryLines.push('  - Xero requires full JavaScript support');
    summaryLines.push('  - Lightpanda minimal JS not sufficient');
  }
  
  fs.writeFileSync(summaryPath, summaryLines.join('\n'));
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
