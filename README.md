# AI Receptionist, Phase 1

Answers calls, answers business questions, checks availability, books/cancels appointments, takes messages, logs calls.
Tested. Business details live in `businesses.json`. Add a business = add an entry + run one command.

## Setup (about 30 minutes)

### 1. Put the code online (free)
1. Create a free account at **github.com**. Tap + > New repository, name it `receptionist`.
2. Tap "uploading an existing file", upload all files from this folder, then Commit.
3. Create a free account at **render.com** > New > Web Service > connect GitHub > pick `receptionist`.
4. Settings: Runtime **Node**, Build Command blank, Start Command `node server.js`, Instance **Free**.
5. Environment variables (Add):
   - `VAPI_SECRET` = any long random password you invent
   - `ADMIN_KEY` = another password (for your admin page)
6. Deploy. Copy your URL (like `https://receptionist-abcd.onrender.com`). Open it: you should see "AI receptionist running".

Note: Render's free tier sleeps when idle (first call may lag) and wipes data on redeploy. Fine for testing. Before real customers, upgrade (about $7/mo) and add a disk, or move to Supabase (Phase 3).

### 2. Create the voice assistant
1. Sign up at **vapi.ai**. Dashboard > API Keys > copy your **Private Key**.
2. Run the creator from a computer (or free GitHub Codespaces / Replit):
   ```
   VAPI_API_KEY=your_key PUBLIC_URL=https://your-app.onrender.com VAPI_SECRET=your_password node create-assistant.js demo-barber
   ```
   It prints `Created assistant: <id>`.

### 3. Get a phone number and test
1. Vapi dashboard > Phone Numbers > Create > free Vapi number (US) > assign the assistant you just made.
2. Call it. Try: book a haircut, ask prices, cancel, ask something it doesn't know.
3. View results: `https://your-app.onrender.com/admin?biz=demo-barber&key=YOUR_ADMIN_KEY`

### 4. Make it your first real business
Edit `businesses.json` (name, hours, services, FAQs, policies). Commit on GitHub, then run step 2 again with a new id for a new assistant.

## What's next
- Phase 2: SMS confirmations/reminders (needs Twilio + A2P registration)
- Phase 3: Google Calendar sync + proper dashboard + database
- Medical/legal clients: not yet; they need HIPAA/privacy-compliant vendors.
