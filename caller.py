# CALLER.PY

import os
import time
import requests
import urllib.parse
from datetime import datetime
from dotenv import load_dotenv

from sheets import lead_sheet, state_sheet

# =========================
# LOAD ENV
# =========================

load_dotenv()

# =========================
# VOBIZ CREDENTIALS
# =========================

AUTH_ID = os.getenv("VOBIZ_AUTH_ID")

AUTH_TOKEN = os.getenv("VOBIZ_AUTH_TOKEN")

BASE_URL = os.getenv("BASE_URL")

# =========================
# API URL
# =========================

url = f"https://api.vobiz.ai/api/v1/Account/{AUTH_ID}/Call/"

# =========================
# HEADERS
# =========================

headers = {
    "Content-Type": "application/json",
    "X-Auth-ID": AUTH_ID,
    "X-Auth-Token": AUTH_TOKEN
}

# =========================
# FETCH LEADS
# =========================

records = lead_sheet.get_all_records()

# =========================
# GET UNIQUE CAMPAIGNS
# =========================

campaigns = set()

for row in records:

    campaign_name = str(
        row.get("Campaign", "")
    ).strip()

    if campaign_name:

        campaigns.add(campaign_name)

# =========================
# RUN CAMPAIGNS
# =========================

for selected_campaign in campaigns:

    print("\n==============================")
    print(f"STARTING CAMPAIGN: {selected_campaign}")
    print("==============================")

    # =========================
    # FILTER CAMPAIGN RECORDS
    # =========================

    campaign_records = []

    for row in records:

        campaign_name = str(
            row.get("Campaign", "")
        ).strip()

        if campaign_name == selected_campaign:

            campaign_records.append(row)

    # =========================
    # REMOVE DUPLICATES
    # =========================

    already_called = set()

    # =========================
    # MAIN CALL LOOP
    # =========================

    for row in campaign_records:

        # =========================
        # WAIT FOR FREE LINE
        # =========================

        while True:
            try:
                # Read both status and timestamp to save API requests
                res = state_sheet.get("A2:B2")
                if res and len(res[0]) > 0:
                    active_call = str(res[0][0]).strip().upper()
                    lock_time_str = res[0][1] if len(res[0]) > 1 else None
                else:
                    active_call = "FALSE"
                    lock_time_str = None
            except Exception as e:
                print("ERROR READING STATE SHEET:", e)
                time.sleep(7)
                continue

            print(f"ACTIVE CALL STATUS: {active_call}")

            if active_call == "FALSE" or active_call == "":
                break

            # Auto-reset if locked for > 3 minutes (180 seconds)
            if active_call == "TRUE" and lock_time_str:
                try:
                    lock_time = datetime.strptime(lock_time_str.strip(), "%Y-%m-%d %H:%M:%S")
                    time_diff = (datetime.now() - lock_time).total_seconds()
                    if time_diff > 180:
                        print(f"[AUTO-RESET] Line lock exceeded 3 minutes ({int(time_diff)}s). Resetting lock...")
                        try:
                            state_sheet.update(range_name="A2:B2", values=[["FALSE", ""]])
                            print("[LINE LOCK AUTO-FREED]")
                        except Exception as e2:
                            print("ERROR AUTO-FREEING LINE:", e2)
                        break
                except Exception as parse_err:
                    print("Error parsing lock timestamp:", parse_err)

            print("WAITING FOR CURRENT CALL TO COMPLETE...")
            time.sleep(7)

        # =========================
        # EXTRACT DATA
        # =========================

        phone_number = str(
            row.get("Phone", "")
        ).strip()

        name = str(
            row.get("Name", "")
        ).strip()

        # =========================
        # SKIP EMPTY NUMBERS
        # =========================

        if not phone_number:
            continue

        # =========================
        # DIAL FORMAT
        # =========================

        # =========================
        # DIAL FORMAT
        # =========================

        if len(phone_number) == 10:

            dial_number = f"+91{phone_number}"

        else:

            dial_number = f"+{phone_number}"

        # =========================
        # PREVENT DUPLICATES
        # =========================

        if phone_number in already_called:
            continue

        already_called.add(phone_number)

        print("\n================================")
        print(f"CALLING: {name}")
        print(f"PHONE: {phone_number}")
        print(f"CAMPAIGN: {selected_campaign}")
        print("================================")

        # =========================
        # PRE-GENERATE AUDIO (LATENCY OPTIMIZATION)
        # =========================

        try:
            print(f"Pre-generating dynamic audio for {name}...")
            encoded_name = urllib.parse.quote(name)
            encoded_campaign = urllib.parse.quote(selected_campaign)
            pre_gen_url = f"{BASE_URL}/pre-generate?name={encoded_name}&campaign={encoded_campaign}&phone={phone_number}"
            
            pre_gen_response = requests.get(pre_gen_url, timeout=10)
            if pre_gen_response.status_code == 200:
                print("[Audio Pre-generated Successfully]")
            else:
                print(f"[Warning] Pre-generation returned status: {pre_gen_response.status_code}")
        except Exception as e:
            print(f"[Warning] Failed to pre-generate audio: {e}")

        # =========================
        # PAYLOAD
        # =========================

        encoded_name = urllib.parse.quote(name)
        encoded_campaign = urllib.parse.quote(selected_campaign)

        payload = {

            "from": "+918071579999",

            "to": dial_number,

            "answer_url":
            f"{BASE_URL}/answer?campaign={encoded_campaign}&name={encoded_name}",

            "answer_method": "POST",

            "hangup_url":
            f"{BASE_URL}/hangup?campaign={encoded_campaign}",

            "hangup_method": "POST"
        }

        # =========================
        # SEND CALL
        # =========================

        try:

            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=7
            )

            print("STATUS CODE:", response.status_code)

            print("RESPONSE:", response.text)

            # =========================
            # MARK LINE BUSY
            # =========================

            try:
                timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                state_sheet.update(
                    range_name="A2:B2",
                    values=[["TRUE", timestamp_str]]
                )
                print(f"[LINE LOCKED] at {timestamp_str}")
            except Exception as e:
                print("ERROR LOCKING LINE:", e)

        except Exception as e:

            print(f"ERROR CALLING {phone_number}")

            print(e)

        # =========================
        # SMALL BUFFER
        # =========================

        time.sleep(2)

# =========================
# ALL CAMPAIGNS COMPLETED
# =========================

print("\n\n==============================")
print("ALL CAMPAIGNS COMPLETED")
print("==============================")
