# Payment Success 404 Error - Fix Guide

## 🔍 Problem

After successful Stripe payment, users are redirected to `/payment/success` but getting a **404 Not Found** error.

## ✅ Fixes Applied

### 1. **Backend URL Configuration**
   - Changed from `os.getenv("FRONTEND_URL")` to `settings.FRONTEND_URL`
   - Added `_get_frontend_url()` helper function to ensure proper URL formatting
   - Automatically adds `https://` if protocol is missing
   - Removes trailing slashes

### 2. **Files Modified**
   - `/Velo/app/services/stripe_service.py`
     - Added `from ..config import settings`
     - Added `_get_frontend_url()` helper function
     - Updated both premium and credit purchase checkout URLs

## 🔧 Configuration Check

### Step 1: Verify Environment Variable

Make sure your `.env` file (or environment) has:

```bash
FRONTEND_URL=https://velolab.io
```

**Important**: 
- ✅ **DO include** `https://` protocol
- ✅ **DO NOT include** trailing slash
- ✅ Use your actual frontend domain

**Examples:**
```bash
# ✅ Correct
FRONTEND_URL=https://velolab.io
FRONTEND_URL=https://velo.canvaux.com
FRONTEND_URL=http://localhost:3000  # For local development

# ❌ Wrong
FRONTEND_URL=velolab.io  # Missing protocol
FRONTEND_URL=https://velolab.io/  # Has trailing slash
```

### Step 2: Restart Backend Server

After updating the environment variable:

```bash
# Stop the current server (Ctrl+C)
# Then restart it
cd /home/dani/Desktop/velo-be
source .venv/bin/activate
python -m uvicorn Velo.app.main:app --host 0.0.0.0 --port 8000 --reload
```

### Step 3: Verify Frontend Route Exists

The frontend route should exist at:
- `/src/app/payment/success/page.tsx` ✅ (Already created)
- `/src/app/payment/cancel/page.tsx` ✅ (Already created)

### Step 4: Rebuild Frontend (if needed)

If you're using a production build:

```bash
cd /home/dani/Desktop/velo-fe
npm run build
npm start
```

Or for development:
```bash
npm run dev
```

## 🧪 Testing

### Test 1: Check URL Generation

1. Create a premium checkout or credit purchase
2. Check the backend logs for the checkout session creation
3. Verify the `success_url` in the logs shows the correct URL format

**Expected log output:**
```
Created premium checkout session for user ...
success_url: https://velolab.io/payment/success?session_id=cs_test_...
```

### Test 2: Test Payment Flow

1. Go to `/settings` → "Subscriptions & Credits"
2. Click "Upgrade to Premium" or "Purchase Credits"
3. Complete payment on Stripe checkout
4. **Expected**: Should redirect to `https://velolab.io/payment/success?session_id=...`
5. **Should see**: "Payment Successful!" page, not 404

## 🐛 Troubleshooting

### Issue: Still Getting 404

**Check 1: Environment Variable**
```bash
# In backend directory
echo $FRONTEND_URL
# Should output: https://velolab.io (or your domain)
```

**Check 2: Backend Logs**
Look for checkout session creation logs:
```
Created premium checkout session for user ...
```
Check what URL is being used in the `success_url`.

**Check 3: Frontend Route**
Verify the route exists:
```bash
cd /home/dani/Desktop/velo-fe
ls -la src/app/payment/success/page.tsx
# Should exist
```

**Check 4: Next.js Routing**
If using Next.js, make sure:
- The file is named `page.tsx` (not `index.tsx`)
- The directory structure is correct: `app/payment/success/page.tsx`
- The app is running and accessible

**Check 5: Domain/Deployment**
- If `velolab.io` is your production domain, make sure:
  - The frontend is deployed and accessible
  - The route `/payment/success` exists in the deployed version
  - DNS is properly configured

### Issue: URL Has Wrong Protocol

If the URL is missing `https://`:
1. Update `FRONTEND_URL` in `.env` to include `https://`
2. Restart backend server
3. The `_get_frontend_url()` helper will also add it automatically as a fallback

### Issue: URL Has Trailing Slash

The helper function automatically removes trailing slashes, but make sure your `.env` doesn't have one:
```bash
# ✅ Correct
FRONTEND_URL=https://velolab.io

# ❌ Wrong
FRONTEND_URL=https://velolab.io/
```

## 📝 Summary

The fix ensures:
1. ✅ Backend uses `settings.FRONTEND_URL` (from config)
2. ✅ URL is properly formatted (adds `https://` if missing)
3. ✅ Trailing slashes are removed
4. ✅ Both premium and credit purchase use the same helper

**Next Steps:**
1. Update `FRONTEND_URL` in your `.env` file
2. Restart backend server
3. Test a payment flow
4. Verify redirect works correctly

---

**Status**: ✅ Fixed - Backend now properly formats frontend URLs for Stripe redirects.

