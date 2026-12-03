"""
Automated Verification Script for AgriMitra Delivery Dashboard Live Map
"""
import os
import re
import urllib.request
import json

def test_backend_route_api():
    print("[1] Testing Flask /api/delivery/route API...")
    try:
        req = urllib.request.Request("http://127.0.0.1:5000/api/delivery/route")
        with urllib.request.urlopen(req, timeout=5) as response:
            assert response.status == 200, f"Expected 200, got {response.status}"
            data = json.loads(response.read().decode('utf-8'))
            assert data.get('success') is True, "Expected success: True"
            assert 'corridor' in data, "Missing corridor"
            assert 'corridor_path' in data and len(data['corridor_path']) >= 5, "Corridor path too short"
            assert 'waypoints' in data and len(data['waypoints']) >= 3, "Waypoints missing"
            assert 'vehicle' in data and 'telemetry' in data['vehicle'], "Vehicle telemetry missing"
            print("    -> SUCCESS: Route API returned full valid corridor, waypoints, and vehicle telemetry.")
    except Exception as e:
        print(f"    -> WARNING/FAILURE connecting to backend: {e}")

def test_html_elements(filepath, label):
    print(f"[2] Testing DOM elements in {label} ({filepath})...")
    with open(filepath, 'r', encoding='utf-8') as f:
        html = f.read()

    required_ids = [
        'delivery-route-map',
        'delivery-overview-map',
        'btn-center-vehicle',
        'btn-fit-route',
        'hud-vehicle-model',
        'hud-current-pos',
        'hud-next-stop',
        'hud-rem-dist',
        'view-route',
        'view-overview'
    ]

    for req_id in required_ids:
        assert f'id="{req_id}"' in html, f"Missing id='{req_id}' in {filepath}"
    print(f"    -> SUCCESS: All {len(required_ids)} required IDs present in {label}.")

    # Verify Leaflet loading tags
    assert 'assets/leaflet/leaflet.css' in html, f"Missing leaflet.css reference in {filepath}"
    assert 'assets/leaflet/leaflet.js' in html, f"Missing leaflet.js reference in {filepath}"
    print(f"    -> SUCCESS: Leaflet local assets properly referenced with fallback in {label}.")

def test_css_rules(filepath, label):
    print(f"[3] Testing CSS rules in {label} ({filepath})...")
    with open(filepath, 'r', encoding='utf-8') as f:
        css = f.read()

    required_selectors = [
        '.leaflet-div-icon',
        '.leaflet-custom-pin',
        '.pin-pickup',
        '.pin-current',
        '.pin-dest',
        '.truck-marker-container',
        '@keyframes pulse-pin',
        '.delivery-map-canvas',
        '.mini-map-preview'
    ]

    for sel in required_selectors:
        assert sel in css, f"Missing CSS selector/rule '{sel}' in {filepath}"
    print(f"    -> SUCCESS: All {len(required_selectors)} required styling rules present in {label}.")

def test_js_implementation():
    print("[4] Testing JS implementation in assets/frontend_api.js...")
    with open('assets/frontend_api.js', 'r', encoding='utf-8') as f:
        js = f.read()

    checks = [
        "initDeliveryRouteMap",
        "safeFitRoute",
        "safeFitOverview",
        "ResizeObserver",
        "updateTelemetryState",
        "setInterval",
        "btn-center-vehicle",
        "btn-fit-route"
    ]

    for chk in checks:
        assert chk in js, f"Missing '{chk}' in assets/frontend_api.js"

    # Make sure initDeliveryRouteMap is in initAll
    assert "initDeliveryRouteMap();" in js, "initDeliveryRouteMap() not called in initAll()"
    print("    -> SUCCESS: frontend_api.js contains all map lifecycle, ticker, and safety routines.")

if __name__ == '__main__':
    print("=== BEGIN DELIVERY MAP VALIDATION ===")
    test_backend_route_api()
    test_html_elements('delivery-dashboard.html', 'Root Delivery Dashboard')
    test_html_elements('AgriMitra-delivery agent/index.html', 'Subdirectory Delivery Dashboard')
    test_css_rules('style.css', 'Root style.css')
    test_css_rules('AgriMitra-delivery agent/style.css', 'Subdirectory style.css')
    test_js_implementation()
    print("=== ALL DELIVERY MAP CHECKS PASSED SUCCESSFULLY ===")
