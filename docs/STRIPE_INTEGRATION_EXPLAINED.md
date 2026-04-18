# Stripe Integration Explained - Simple Guide

## 🎯 How Stripe Works with Your FastAPI Application

### Simple Overview

Think of Stripe as a **payment middleman** between your users and your application:

```
User → Your FastAPI App → Stripe → Payment Processor → Bank
                ↓
         Your Database (credits, subscriptions)
```

### The Flow:

1. **User wants to buy something** (premium plan or credits)
2. **Your FastAPI app** creates a payment request and sends it to Stripe
3. **Stripe** handles the actual payment (card processing, security, etc.)
4. **Stripe sends a webhook** back to your app when payment succeeds
5. **Your app** grants credits/subscription to the user

---

## 📦 What are Products in Stripe?

### Why You Need Products:

**Products** in Stripe are like items in a store catalog. They define:
- What you're selling (Premium Plan, Credits, etc.)
- How much it costs
- What the customer gets

### In Your Case:

1. **Premium Plan Product** ($20)
   - Price: $20.00
   - What user gets: 500 credits + 100 bonus credits = 600 total credits

2. **Credits Product** ($1 = 10 credits)
   - Price: $1.00 (minimum)
   - What user gets: 10 credits per $1

### How Products Work:

```
Stripe Dashboard:
├── Products
│   ├── Premium Plan
│   │   └── Price: $20.00 (one-time payment)
│   └── Credits Purchase
│       └── Price: $1.00 (one-time payment)
```

**In Your Code:**
- You reference products by their **Price ID** (starts with `price_...`)
- When creating a checkout, you tell Stripe: "Use this price ID"
- Stripe knows what to charge and what to show the user

---

## 🔔 What are Webhooks?

### Why You Need Webhooks:

**Webhooks** are like **notifications** from Stripe to your app. They tell you:
- ✅ "Payment succeeded!"
- ❌ "Payment failed!"
- 🔄 "Subscription was updated!"

### The Problem Webhooks Solve:

**Without Webhooks:**
```
User pays → Stripe processes → ??? → User waits
                          (Your app doesn't know payment succeeded!)
```

**With Webhooks:**
```
User pays → Stripe processes → Webhook sent → Your app knows → Grants credits
```

### How Webhooks Work:

1. **User completes payment** on Stripe checkout page
2. **Stripe processes payment** (takes a few seconds)
3. **Stripe sends webhook** to your app: `POST /api/v2/payments/webhook`
4. **Your app receives webhook**, verifies it's from Stripe, then:
   - Updates payment status in database
   - Grants credits to user
   - Activates subscription

### Webhook Events You're Listening For:

- `checkout.session.completed` - User completed payment
- `payment_intent.succeeded` - Payment was successful
- `payment_intent.payment_failed` - Payment failed

---

## 🔄 Complete Flow Example: User Buys Premium Plan

### Step-by-Step:

1. **User clicks "Upgrade to Premium"** in your frontend
2. **Frontend calls your API**: `POST /api/v2/subscriptions/premium/create-checkout`
3. **Your FastAPI app**:
   - Creates a Stripe checkout session
   - Returns checkout URL to frontend
4. **User redirected to Stripe** checkout page
5. **User enters card** and pays $20
6. **Stripe processes payment** (validates card, charges money)
7. **Stripe sends webhook** to your app: `checkout.session.completed`
8. **Your webhook handler** (`/api/v2/payments/webhook`):
   - Verifies webhook signature (security check)
   - Extracts payment info
   - Creates `UserSubscription` record (premium, active)
   - Creates `PaymentTransaction` record
   - Grants 600 credits to user
   - Updates `CreditBalance`
9. **User redirected back** to your app (success page)
10. **User now has premium** and 600 credits!

---

## ✅ How to Verify Stripe Integration is Working

### Test Checklist:

#### 1. **Check Environment Variables**

```bash
# In your .env file, verify these exist:
STRIPE_SECRET_KEY=sk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
STRIPE_PREMIUM_PLAN_PRICE_ID=price_...
```

#### 2. **Test Free Plan Activation** (No Stripe needed)

```bash
curl -X POST 'http://localhost:8000/api/v2/subscriptions/free/activate' \
  -H 'Authorization: Bearer YOUR_TOKEN'
```

**Expected Response:**
```json
{
  "status": "success",
  "message": "Free plan activated successfully",
  "data": {
    "subscription_id": "...",
    "credits_granted": 100
  }
}
```

**Check Database:**
- `user_subscriptions` table should have a record with `plan_type='free'`
- `credit_balances` table should show `balance=100`
- `credit_transactions` table should have a transaction record

#### 3. **Test Premium Checkout Creation**

```bash
curl -X POST 'http://localhost:8000/api/v2/subscriptions/premium/create-checkout' \
  -H 'Authorization: Bearer YOUR_TOKEN'
```

**Expected Response:**
```json
{
  "status": "success",
  "message": "Checkout session created",
  "data": {
    "checkout_url": "https://checkout.stripe.com/c/pay/...",
    "session_id": "cs_test_..."
  }
}
```

**What to Check:**
- ✅ You get a checkout URL (not an error)
- ✅ URL starts with `https://checkout.stripe.com`
- ✅ You can open the URL in browser

#### 4. **Test Complete Payment Flow** (End-to-End)

**Step 1:** Create checkout
```bash
curl -X POST 'http://localhost:8000/api/v2/subscriptions/premium/create-checkout' \
  -H 'Authorization: Bearer YOUR_TOKEN'
```

**Step 2:** Open checkout URL in browser

**Step 3:** Use test card: `4242 4242 4242 4242`
- Expiry: Any future date (e.g., 12/25)
- CVC: Any 3 digits (e.g., 123)
- ZIP: Any 5 digits (e.g., 12345)

**Step 4:** Complete payment

**Step 5:** Check your database:
```sql
-- Check subscription
SELECT * FROM user_subscriptions WHERE user_id = 'YOUR_USER_ID';
-- Should show: plan_type='premium', status='active'

-- Check credits
SELECT * FROM credit_balances WHERE user_id = 'YOUR_USER_ID';
-- Should show: balance=600 (or 100 + 600 if free plan was activated)

-- Check payment
SELECT * FROM payment_transactions WHERE user_id = 'YOUR_USER_ID';
-- Should show: status='completed', amount=20.00
```

**Step 6:** Check server logs for webhook:
```
INFO: Webhook received: checkout.session.completed
INFO: Processing payment for user: ...
INFO: Granted 600 credits to user: ...
```

#### 5. **Test Webhook Directly** (Using Stripe CLI)

**Install Stripe CLI:**
```bash
# macOS
brew install stripe/stripe-cli/stripe

# Linux
# Download from https://stripe.com/docs/stripe-cli
```

**Login:**
```bash
stripe login
```

**Forward webhooks to your local server:**
```bash
stripe listen --forward-to localhost:8000/api/v2/payments/webhook
```

**In another terminal, trigger a test event:**
```bash
stripe trigger checkout.session.completed
```

**Check your server logs** - you should see:
- Webhook received
- Payment processed
- Credits granted

#### 6. **Test Credit Purchase**

```bash
curl -X POST 'http://localhost:8000/api/v2/payments/credits/create-checkout' \
  -H 'Authorization: Bearer YOUR_TOKEN' \
  -H 'Content-Type: application/json' \
  -d '{"amount_usd": 10.00}'
```

**Expected:**
- Get checkout URL
- Complete payment with test card
- User gets 100 credits (10 * 10)

#### 7. **Test Credit Balance Check**

```bash
curl -X GET 'http://localhost:8000/api/v2/subscriptions/credits/balance' \
  -H 'Authorization: Bearer YOUR_TOKEN'
```

**Expected Response:**
```json
{
  "status": "success",
  "data": {
    "balance": 100,
    "total_earned": 100,
    "total_spent": 0
  }
}
```

---

## 🔍 Verification Checklist

### ✅ Basic Checks:

- [ ] Environment variables are set correctly
- [ ] Free plan activation works (gives 100 credits)
- [ ] Premium checkout URL is generated
- [ ] Can open Stripe checkout page
- [ ] Test payment completes successfully
- [ ] Webhook is received by your app
- [ ] Credits are granted after payment
- [ ] Database records are created correctly

### ✅ Database Verification:

```sql
-- Check subscriptions
SELECT id, user_id, plan_type, status, credits_granted, is_free_plan_activated 
FROM user_subscriptions;

-- Check credit balances
SELECT user_id, balance, total_earned, total_spent 
FROM credit_balances;

-- Check credit transactions
SELECT id, user_id, transaction_type, amount, balance_before, balance_after, created_at 
FROM credit_transactions 
ORDER BY created_at DESC;

-- Check payment transactions
SELECT id, user_id, amount, status, payment_type, credits_purchased, created_at 
FROM payment_transactions 
ORDER BY created_at DESC;
```

### ✅ Stripe Dashboard Checks:

1. **Go to Stripe Dashboard** → **Payments**
   - Should see test payments you made
   - Status should be "Succeeded"

2. **Go to Stripe Dashboard** → **Customers**
   - Should see customer records for users who made payments

3. **Go to Stripe Dashboard** → **Webhooks**
   - Click on your webhook endpoint
   - Should see "Recent events" with successful deliveries
   - Check "Response" - should be 200 OK

---

## 🐛 Common Issues & Solutions

### Issue: "Invalid API Key"
**Solution:** Check `STRIPE_SECRET_KEY` in `.env` - make sure it's a test key (`sk_test_...`)

### Issue: "Webhook signature verification failed"
**Solution:** 
- Check `STRIPE_WEBHOOK_SECRET` is correct
- If using Stripe CLI, use the secret from `stripe listen` command
- Make sure webhook endpoint receives raw request body

### Issue: "Price not found"
**Solution:**
- Verify `STRIPE_PREMIUM_PLAN_PRICE_ID` exists in Stripe dashboard
- Make sure price ID starts with `price_`
- Check you're using test mode price IDs (not live mode)

### Issue: "Payment succeeds but credits not granted"
**Solution:**
- Check webhook is being received (check server logs)
- Verify webhook handler is processing correctly
- Check database for errors
- Verify webhook secret is correct

### Issue: "Checkout page doesn't load"
**Solution:**
- Verify Stripe publishable key is set (for frontend)
- Check checkout URL is valid
- Make sure you're in Stripe test mode

---

## 📊 Monitoring & Debugging

### Check Server Logs:

```bash
# Look for these log messages:
- "Activated free plan for user: ..."
- "Webhook received: checkout.session.completed"
- "Processing payment for user: ..."
- "Granted X credits to user: ..."
- "Error activating free plan: ..." (if errors)
```

### Check Stripe Dashboard:

1. **Events Log** (Developers → Events)
   - See all webhook events
   - Check if events are being sent
   - See event payloads

2. **Webhook Logs** (Developers → Webhooks)
   - See webhook delivery attempts
   - Check response codes (should be 200)
   - See error messages if webhooks fail

3. **Payment Logs** (Payments)
   - See all payment attempts
   - Check payment status
   - See payment details

---

## 🎯 Quick Test Script

Create a file `test_stripe_integration.py`:

```python
import asyncio
import sys
sys.path.insert(0, '.')

from Velo.app.database.db import get_session
from Velo.app.database.models import User, UserSubscription, CreditBalance, PaymentTransaction
from Velo.app.services.stripe_service import StripeService
from sqlalchemy import select

async def test_integration():
    async for db in get_session():
        try:
            # Get user
            user_query = select(User).where(User.username == "salman")
            result = await db.execute(user_query)
            user = result.scalar_one_or_none()
            
            if not user:
                print("❌ User not found")
                return
            
            print(f"✅ User found: {user.username}")
            
            # Check free plan
            sub_query = select(UserSubscription).where(
                UserSubscription.user_id == user.id,
                UserSubscription.plan_type == "free"
            )
            sub_result = await db.execute(sub_query)
            free_sub = sub_result.scalar_one_or_none()
            
            if free_sub:
                print(f"✅ Free plan activated: {free_sub.id}")
            else:
                print("⚠️  Free plan not activated")
            
            # Check credits
            credit_query = select(CreditBalance).where(CreditBalance.user_id == user.id)
            credit_result = await db.execute(credit_query)
            credits = credit_result.scalar_one_or_none()
            
            if credits:
                print(f"✅ Credits: Balance={credits.balance}, Earned={credits.total_earned}, Spent={credits.total_spent}")
            else:
                print("⚠️  No credit balance found")
            
            # Check payments
            payment_query = select(PaymentTransaction).where(PaymentTransaction.user_id == user.id)
            payment_result = await db.execute(payment_query)
            payments = payment_result.scalars().all()
            
            print(f"✅ Payments: {len(payments)} total")
            for p in payments:
                print(f"   - {p.payment_type}: ${p.amount}, Status: {p.status.value}, Credits: {p.credits_purchased}")
            
        except Exception as e:
            print(f"❌ Error: {e}")
            import traceback
            traceback.print_exc()
        break

if __name__ == "__main__":
    asyncio.run(test_integration())
```

Run it:
```bash
python test_stripe_integration.py
```

---

## 📝 Summary

### Products:
- Define what you're selling and how much it costs
- Stored in Stripe dashboard
- Referenced by Price ID in your code

### Webhooks:
- Notifications from Stripe to your app
- Tell you when payments succeed/fail
- Critical for granting credits automatically

### The Flow:
1. User wants to buy → Your app creates checkout
2. User pays on Stripe → Stripe processes payment
3. Stripe sends webhook → Your app grants credits
4. User gets what they paid for → Happy customer!

### Verification:
- Test each endpoint individually
- Check database after each operation
- Monitor Stripe dashboard for events
- Check server logs for errors

---

**Your Stripe integration is working correctly if:**
- ✅ Free plan activation grants 100 credits
- ✅ Premium checkout URL is generated
- ✅ Payments complete successfully
- ✅ Webhooks are received and processed
- ✅ Credits are granted after payment
- ✅ Database records are created correctly

