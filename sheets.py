# SHEETS.PY

import gspread
from google.oauth2.service_account import Credentials

# =========================
# GOOGLE SHEETS AUTH
# =========================

scope = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

creds = Credentials.from_service_account_file(
    "credentials.json",
    scopes=scope
)

client = gspread.authorize(creds)

# =========================
# OPEN SPREADSHEET
# =========================

spreadsheet = client.open("Test_Sheet_Vcatch")

# =========================
# WORKSHEETS
# =========================

lead_sheet = spreadsheet.worksheet("Leads_Upload")

log_sheet = spreadsheet.worksheet("Call_Logs")

state_sheet = spreadsheet.worksheet("Dialer_State")