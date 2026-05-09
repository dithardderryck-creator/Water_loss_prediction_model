#!/usr/bin/env python3
"""
Water Loss Prediction System - Startup Script
Easy way to launch the web UI
"""

import os
import sys
import time
from pathlib import Path

def check_dependencies():
    """Check if all required packages are installed"""
    print("🔍 Checking dependencies...")
    
    required_packages = [
        ('flask', 'Flask'),
        ('flask_cors', 'Flask-CORS'),
        ('sklearn', 'scikit-learn'),
        ('numpy', 'numpy'),
        ('pandas', 'pandas'),
        ('serial', 'pyserial')
    ]
    
    missing = []
    for import_name, display_name in required_packages:
        try:
            __import__(import_name)
        except ImportError:
            missing.append(display_name)
    
    if missing:
        print(f"❌ Missing packages: {', '.join(missing)}")
        print("\n📦 Install them with:")
        print("   pip install -r requirements.txt")
        sys.exit(1)
    
    print("✅ All dependencies found!")

def main():
    """Main startup function"""
    print("""
    ╔════════════════════════════════════════════════════════╗
    ║   🌱 Water Loss Prediction System - Web UI v2.0        ║
    ║   Advanced AI-powered plant monitoring                 ║
    ╚════════════════════════════════════════════════════════╝
    """)
    
    # Check dependencies
    check_dependencies()
    
    print("\n🚀 Starting web server...")
    print("   📱 Dashboard: http://localhost:9000")
    print("   ⏱️  Server starting...\n")
    
    # Import and run Flask app
    try:
        from app import app
        
        print("\n" + "="*60)
        print("✅ Dashboard is ready!")
        print("="*60)
        print("\n📖 Instructions:")
        print("   1. Open your browser to: http://localhost:9000")
        print("   2. Click 'Start Monitoring' button")
        print("   3. Watch real-time predictions appear")
        print("\n💡 Features:")
        print("   • Real-time soil moisture readings")
        print("   • Daily water loss predictions")
        print("   • Automatic soil type detection")
        print("   • Time-to-depletion countdown")
        print("\n⏸️  Press Ctrl+C to stop the server\n")
        print("="*60 + "\n")
        
        # Run the app
        app.run(debug=False, host='0.0.0.0', port=9000, use_reloader=False)
        
    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n👋 Dashboard stopped. Goodbye!")
        sys.exit(0)

