import sys
import datetime
from sheets import log_sheet, state_sheet

print("📡 Testing Google Sheets integration...")

try:
    print(f"1. Reading Dialer_State cell A2...")
    val = state_sheet.acell("A2").value
    print(f"   A2 Value: {val}")
except Exception as e:
    print(f"❌ Error reading Dialer_State: {e}")
    sys.exit(1)

try:
    print(f"2. Testing write to Dialer_State...")
    state_sheet.update(range_name="A2", values=[[val]])
    print(f"   Successfully wrote current value back.")
except Exception as e:
    print(f"❌ Error writing to Dialer_State: {e}")

try:
    print(f"3. Testing append_row to Call_Logs...")
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_sheet.append_row([
        "9207244681",
        "CONNECTED",
        "TEST_STAGING",
        timestamp,
        "Staging Test"
    ])
    print(f"   ✅ SUCCESS: Successfully appended test row to Call_Logs!")
except Exception as e:
    print(f"❌ Error appending row to Call_Logs: {e}")
    print("\n💡 Tip: If you get a 'protected cell' error, you must open your Test_Sheet_Vcatch in the browser and remove all protections under Data -> Protect sheets and ranges.")
