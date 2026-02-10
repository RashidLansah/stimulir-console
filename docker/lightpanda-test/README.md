# Lightpanda Xero Test

Tests Xero login page compatibility with Lightpanda browser.

## Overview

This test verifies if Lightpanda (minimal JS headless browser) can render Xero's React SPA login form. If successful, we can use Lightpanda for bookkeeper automation with 10-50x speedup.

## Test Flow

1. **Connect** to Lightpanda via Chrome DevTools Protocol (CDP)
2. **Navigate** to https://login.xero.com/
3. **Wait** 3 seconds for React SPA to render
4. **Check** for login form elements (email, password, button)
5. **Capture** screenshots at each step
6. **Report** timeline + success/failure

## Quick Start

### Option 1: Single Container (Recommended)

```bash
# Build and run test
docker build -t lightpanda-xero-test .
docker run --rm -v $(pwd)/output:/tmp/lightpanda-test lightpanda-xero-test

# Check results
ls output/
# timeline.json - Full test results
# summary.txt - Human-readable summary
# final-screenshot.png - Last screenshot
```

### Option 2: Docker Compose (Separate Services)

```bash
# Build and run
docker-compose up --abort-on-container-exit

# Check results
docker-compose logs test-runner
docker volume ls | grep lightpanda
```

## Interpreting Results

### ✅ Success
- Login form detected
- Timeline shows all 7 steps completed
- Screenshots show rendered form
- **Action**: Proceed with Lightpanda for bookkeeper worker

### ❌ Failure
- Login form NOT detected
- Screenshots show blank/partial page
- **Action**: Fall back to Chrome headless (Playwright)

## Output Files

```
/tmp/lightpanda-test/
├── timeline.json           # Detailed step-by-step results
├── summary.txt             # Human-readable summary
├── final-screenshot.png    # Last state screenshot
└── no-form-screenshot.png  # Screenshot if form not found
```

## Timeline JSON Structure

```json
{
  "success": true/false,
  "duration_ms": 5234,
  "timeline": [
    {
      "step": 1,
      "action": "connect",
      "url": "http://lightpanda:9222",
      "timestamp": "2026-02-08T10:30:00Z",
      "success": true
    },
    {
      "step": 4,
      "action": "check_login_form",
      "form_found": true,
      "selector_used": "input[type='email']"
    }
  ],
  "screenshots_count": 3
}
```

## Environment Variables

- `LIGHTPANDA_URL`: CDP endpoint (default: http://lightpanda:9222)
- `OUTPUT_DIR`: Where to save results (default: /tmp/lightpanda-test)

## Troubleshooting

### "Connection refused"
Lightpanda not ready. Check health:
```bash
curl http://localhost:9222/json/version
```

### "Form not found"
Xero may require full Chrome. This is expected - fall back to Chrome headless.

### Blank screenshots
Increase wait time in test script (line 75: `waitForTimeout(3000)`).

## Next Steps

After test completes:

1. **If SUCCESS**: Build step executor with Lightpanda
2. **If FAILURE**: Use Chrome headless with same Playwright API
3. **Either way**: Timeline + screenshot storage schema is the same
