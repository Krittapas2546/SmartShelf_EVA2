@echo off
echo 🌐 Starting Gateway Mock API...
echo.

REM Change to gateway directory
cd /d "E:\GitHub\SmartShelf_EVA2\gateway-mock-api"

REM Check if package.json exists
if not exist "package.json" (
    echo ❌ Error: package.json not found!
    echo Please ensure you're in the correct directory.
    pause
    exit /b 1
)

REM Install dependencies if node_modules doesn't exist
if not exist "node_modules" (
    echo 📦 Installing dependencies...
    npm install
)

REM Start the mock API
echo 🚀 Starting Gateway Mock API server...
echo 🌐 Mock API will be available at: http://localhost:3001
echo 📋 API Documentation: http://localhost:3001
echo.

node app.js

echo.
echo 🛑 Gateway Mock API stopped.
pause