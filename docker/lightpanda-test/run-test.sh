#!/bin/bash
# Run Lightpanda Xero Test
# Usage: ./run-test.sh [--build]

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

BUILD_FLAG=""
if [ "$1" == "--build" ]; then
    BUILD_FLAG="--build"
    echo "🔨 Building fresh images..."
fi

echo "🧪 Running Lightpanda Xero Test"
echo "================================"

# Create output directory
mkdir -p ./output

# Run test
docker run --rm \
    $BUILD_FLAG \
    -v "$(pwd)/output:/tmp/lightpanda-test" \
    -p 9222:9222 \
    --name lightpanda-xero-test \
    lightpanda-xero-test:latest

# Check exit code
if [ $? -eq 0 ]; then
    echo ""
    echo "✅ TEST PASSED - Lightpanda works with Xero!"
else
    echo ""
    echo "❌ TEST FAILED - Xero requires Chrome headless"
fi

echo ""
echo "📊 Results:"
echo "  Timeline: ./output/timeline.json"
echo "  Summary:  ./output/summary.txt"

if [ -f ./output/final-screenshot.png ]; then
    echo "  Screenshot: ./output/final-screenshot.png"
fi
