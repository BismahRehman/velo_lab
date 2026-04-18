# Stripe Integration - Complete Implementation Guide

## 📋 Table of Contents

1. [Overview](#overview)
2. [Architecture Overview](#architecture-overview)
3. [Backend Implementation](#backend-implementation)
4. [Frontend Implementation](#frontend-implementation)
5. [Complete Payment Flows](#complete-payment-flows)
6. [Database Models](#database-models)
7. [API Endpoints](#api-endpoints)
8. [Configuration & Setup](#configuration--setup)
9. [Testing Guide](#testing-guide)
10. [Troubleshooting](#troubleshooting)
11. [Code Structure](#code-structure)

---

## 🎯 Overview

This document explains how Stripe payment integration is implemented in the Velo application. The integration supports:

- **Free Plan**: One-time activation, grants 100 credits
- **Premium Plan**: $20 one-time payment, grants 600 credits (500 + 100 bonus)
- **Manual Credit Purchase**: $1 = 10 credits (users can buy any amount)
- **Credit Deduction**: 10 credits per minute of recipe run/update

### Key Concepts

- **Credits**: Virtual currency used to run recipes
- **Subscriptions**: Plans that grant credits (Free or Premium)
- **Checkout Sessions**: Stripe-hosted payment pages
- **Webhooks**: Stripe events sent to our backend after payment

---

## 🏗️ Architecture Overview

### High-Level Flow

```
User Action (Frontend)
    ↓
API Call to Backend
    ↓
Backend Creates Stripe Checkout Session
    ↓
User Redirected to Stripe Checkout (Hosted Page)
    ↓
User Completes Payment on Stripe
    ↓
Stripe Sends Webhook to Backend
    ↓
Backend Processes Payment & Grants Credits
    ↓
Stripe Redirects User Back to Frontend Success Page
    ↓
Frontend Displays Success & Refreshes Credit Balance
```

### Components

**Backend:**
- `stripe_service.py` - Core Stripe logic
- `credit_service.py` - Credit management
- `subscriptions.py` - Subscription API endpoints
- `payments.py` - Payment API endpoints & webhooks
- Database models for subscriptions, credits, transactions

**Frontend:**
- `subscriptionStore.ts` - State management (Zustand)
- `SubscriptionSection.tsx` - Main UI component
- `SubscriptionCard.tsx` - Plan display cards
- `CreditPurchase.tsx` - Manual credit purchase form
- `CreditBalanceCard.tsx` - Balance display
- `CreditTransactionsTable.tsx` - Transaction history
- API functions in `backend/subscriptions/` and `backend/payments/`

---

## 🔧 Backend Implementation

### 1. Database Models

Location: `Velo/app/database/models.py`

#### UserSubscription Model
Tracks user subscription plans:
```python
class UserSubscription(Base):
    plan_type: SubscriptionPlan  # "free" or "premium"
    status: SubscriptionStatus     # "active", "cancelled", "expired"
    stripe_subscription_id        # Stripe subscription ID (if applicable)
    stripe_customer_id           # Stripe customer ID
    credits_granted              # Credits given for this subscription
    is_free_plan_activated       # Boolean: free plan can only be activated once
```

#### CreditBalance Model
Tracks user's current credit balance:
```python
class CreditBalance(Base):
    balance: int                 # Current available credits
    total_earned: int            # Total credits ever earned
    total_spent: int             # Total credits ever spent
```

#### CreditTransaction Model
Logs all credit transactions:
```python
class CreditTransaction(Base):
    transaction_type: TransactionType  # "subscription_grant", "manual_purchase", "recipe_run", etc.
    amount: int                        # Credits added/deducted
    balance_before: int                # Balance before transaction
    balance_after: int                 # Balance after transaction
    description: str                   # Human-readable description
```

#### PaymentTransaction Model
Records all Stripe payments:
```python
class PaymentTransaction(Base):
    stripe_payment_intent_id    # Stripe payment intent ID
    amount: float                # Payment amount in USD
    currency: str                # "usd"
    status: PaymentStatus        # "completed", "pending", "failed"
    payment_type: str            # "subscription" or "credits"
```

### 2. Stripe Service

Location: `Velo/app/services/stripe_service.py`

#### Key Functions

**`create_or_get_customer(user, db)`**
- Creates Stripe customer if doesn't exist
- Stores `stripe_customer_id` in database
- Returns customer ID for use in checkout sessions

**`activate_free_plan(user, db)`**
- Checks if free plan already activated (one-time only)
- Creates `UserSubscription` record with plan_type="free"
- Grants 100 credits via `_grant_credits()`
- Sets `is_free_plan_activated = True`

**`create_premium_subscription(user, db)`**
- Checks if user already has active premium subscription
- Creates Stripe checkout session for $20
- Returns checkout URL for frontend redirect
- Payment processing happens via webhook

**`create_credit_purchase_checkout(user, amount_usd, db)`**
- Calculates credits: `amount_usd * 10`
- Creates Stripe checkout session for custom amount
- Returns checkout URL
- Payment processing happens via webhook

**`handle_webhook(event, db)`**
- Receives Stripe webhook events
- Handles `checkout.session.completed` - processes payment
- Handles `payment_intent.succeeded` - confirms payment
- Handles `payment_intent.payment_failed` - logs failure
- Grants credits after successful payment

**`_grant_credits(user_id, amount, description, db)`**
- Internal function to add credits
- Updates `CreditBalance` (balance, total_earned)
- Creates `CreditTransaction` record
- Returns new balance

### 3. Credit Service

Location: `Velo/app/services/credit_service.py`

#### Key Functions

**`get_balance(user_id, db)`**
- Gets or creates `CreditBalance` for user
- Returns current balance, total_earned, total_spent

**`deduct_credits(user_id, amount, description, recipe_id, db)`**
- Checks if user has enough credits
- Deducts credits from balance
- Updates `total_spent`
- Creates transaction record
- Raises error if insufficient credits

**`add_credits(user_id, amount, description, db)`**
- Adds credits to balance
- Updates `total_earned`
- Creates transaction record

**`refund_credits(user_id, amount, description, db)`**
- Refunds credits (used when recipe fails)
- Adds credits back to balance
- Creates transaction record

### 4. API Endpoints

#### Subscriptions Endpoints
Location: `Velo/app/api/endpoints/subscriptions.py`

**`POST /api/v2/subscriptions/free/activate`**
- Activates free plan for user
- Returns subscription details and credits granted

**`POST /api/v2/subscriptions/premium/create-checkout`**
- Creates premium checkout session
- Returns `checkout_url` for redirect

**`GET /api/v2/subscriptions/status`**
- Returns user's subscription status
- Returns credit balance
- Returns transaction history

**`GET /api/v2/subscriptions/credits/balance`**
- Returns current credit balance

**`GET /api/v2/subscriptions/credits/transactions`**
- Returns credit transaction history

#### Payments Endpoints
Location: `Velo/app/api/endpoints/payments.py`

**`POST /api/v2/payments/credits/create-checkout`**
- Creates checkout session for manual credit purchase
- Request body: `{ "amount_usd": 10.00 }`
- Returns `checkout_url`

**`POST /api/v2/payments/webhook`**
- Receives Stripe webhook events
- Validates webhook signature
- Processes payment events
- Grants credits after successful payment

### 5. Credit Deduction in Recipe Operations

#### Recipe Run
Location: `Velo/app/api/endpoints/recipe_new.py`

**Flow:**
1. User calls `POST /api/v1/recipe_new`
2. Estimate execution time (or use default)
3. Calculate required credits: `time_minutes * 10`
4. Check if user has enough credits
5. **Deduct credits BEFORE starting recipe**
6. Start recipe execution
7. If recipe fails, **refund credits**

**Code Example:**
```python
# Estimate time (simplified)
estimated_minutes = 5  # or calculate based on data size
required_credits = estimated_minutes * 10

# Deduct credits
await CreditService.deduct_credits(
    user_id=user.id,
    amount=required_credits,
    description=f"Recipe run: {recipe_name}",
    recipe_id=recipe_id,
    db=db
)

try:
    # Run recipe...
    result = await run_recipe(...)
except Exception as e:
    # Refund credits on failure
    await CreditService.refund_credits(
        user_id=user.id,
        amount=required_credits,
        description=f"Refund for failed recipe: {recipe_name}",
        db=db
    )
    raise
```

#### Recipe Update
Location: `Velo/app/api/endpoints/update_recipe.py`

Same flow as recipe run - deduct credits before update, refund on failure.

---

## 🎨 Frontend Implementation

### 1. State Management

Location: `src/store/subscriptionStore.ts`

**Zustand Store** manages:
- `subscriptionStatus` - User's subscription plans
- `creditBalance` - Current balance and stats
- `creditTransactions` - Transaction history
- `isLoading` - Loading state
- `error` - Error messages

**Key Functions:**
- `fetchSubscriptionStatus()` - Gets subscription info
- `fetchCreditBalance()` - Gets current balance
- `fetchCreditTransactions()` - Gets transaction history
- `refreshAll()` - Refreshes all data

### 2. API Functions

#### Subscriptions API
Location: `src/lib/api/backend/subscriptions/index.ts`

**Functions:**
- `activateFreePlan()` - Calls backend to activate free plan
- `createPremiumCheckout()` - Creates premium checkout session
- `getSubscriptionStatus()` - Gets subscription status
- `getCreditBalance()` - Gets credit balance
- `getCreditTransactions()` - Gets transaction history

#### Payments API
Location: `src/lib/api/backend/payments/index.ts`

**Functions:**
- `createCreditPurchaseCheckout(amount_usd)` - Creates credit purchase checkout

### 3. UI Components

#### SubscriptionSection
Location: `src/components/subscriptions/SubscriptionSection.tsx`

**Main container component** that:
- Fetches subscription data on mount
- Displays all subscription-related UI
- Handles refresh after actions

#### SubscriptionCard
Location: `src/components/subscriptions/SubscriptionCard.tsx`

**Displays subscription plans:**
- Free Plan card with "Activate Free Plan" button
- Premium Plan card with "Upgrade to Premium" button
- Shows plan details, credits, pricing
- Handles button clicks and redirects

**Key Functions:**
- `handleActivateFree()` - Calls API, shows success message
- `handleUpgradeToPremium()` - Creates checkout, redirects to Stripe

#### CreditPurchase
Location: `src/components/subscriptions/CreditPurchase.tsx`

**Form for manual credit purchase:**
- Input field for USD amount
- Real-time credit calculation (10 credits per $1)
- "Purchase Credits" button
- Redirects to Stripe checkout

#### CreditBalanceCard
Location: `src/components/subscriptions/CreditBalanceCard.tsx`

**Displays credit balance:**
- Current balance (large number)
- Total earned (green)
- Total spent (red)

#### CreditTransactionsTable
Location: `src/components/subscriptions/CreditTransactionsTable.tsx`

**Transaction history table:**
- Date, type, amount, balance changes
- Color-coded by transaction type
- Sorted by date (newest first)

### 4. Pages

#### Settings Page
Location: `src/app/settings/page.tsx`

**Includes SubscriptionSection** component in the settings page.

#### Payment Success Page
Location: `src/app/payment/success/page.tsx`

**Handles Stripe redirect after payment:**
- Gets `session_id` from URL query params
- Waits for webhook processing (2 seconds)
- Refreshes subscription data
- Shows success message
- Provides buttons to go to settings or recipes

#### Payment Cancel Page
Location: `src/app/payment/cancel/page.tsx`

**Shows cancellation message** when user cancels payment.

### 5. Authentication

Location: `src/lib/api/apiClient.ts`

**API Client** handles authentication:
- Gets token from store or cookies
- Adds `Authorization: Bearer <token>` header
- Handles 401 errors (session expired)
- Shows error messages

---

## 🔄 Complete Payment Flows

### Flow 1: Free Plan Activation

```
1. User clicks "Activate Free Plan" button
   ↓
2. Frontend: SubscriptionCard.handleActivateFree()
   ↓
3. Frontend: activateFreePlan() API call
   ↓
4. Backend: POST /api/v2/subscriptions/free/activate
   ↓
5. Backend: StripeService.activate_free_plan()
   - Checks if already activated
   - Creates UserSubscription (plan_type="free")
   - Grants 100 credits via _grant_credits()
   ↓
6. Backend: Returns success response
   ↓
7. Frontend: Shows success toast
   ↓
8. Frontend: Refreshes subscription data
   ↓
9. UI Updates: Balance shows +100 credits
```

### Flow 2: Premium Subscription Purchase

```
1. User clicks "Upgrade to Premium" button
   ↓
2. Frontend: SubscriptionCard.handleUpgradeToPremium()
   ↓
3. Frontend: createPremiumCheckout() API call
   ↓
4. Backend: POST /api/v2/subscriptions/premium/create-checkout
   ↓
5. Backend: StripeService.create_premium_subscription()
   - Creates Stripe checkout session ($20)
   - Sets success_url: https://velolab.io/payment/success?session_id={CHECKOUT_SESSION_ID}
   - Sets cancel_url: https://velolab.io/payment/cancel
   ↓
6. Backend: Returns checkout_url
   ↓
7. Frontend: window.location.href = checkout_url
   ↓
8. User redirected to Stripe Checkout (hosted page)
   ↓
9. User enters card details and completes payment
   ↓
10. Stripe processes payment
    ↓
11. Stripe sends webhook: checkout.session.completed
    ↓
12. Backend: POST /api/v2/payments/webhook
    - Validates webhook signature
    - Processes checkout.session.completed event
    ↓
13. Backend: StripeService._handle_checkout_completed()
    - Creates PaymentTransaction record
    - Creates UserSubscription (plan_type="premium")
    - Grants 600 credits via _grant_credits()
    ↓
14. Stripe redirects user to: /payment/success?session_id=cs_...
    ↓
15. Frontend: PaymentSuccessPage loads
    - Gets session_id from URL
    - Waits 2 seconds for webhook processing
    - Refreshes subscription data
    ↓
16. UI Updates: Shows success message, balance shows +600 credits
```

### Flow 3: Manual Credit Purchase

```
1. User enters amount (e.g., $10) in CreditPurchase form
   ↓
2. User clicks "Purchase Credits" button
   ↓
3. Frontend: CreditPurchase.handlePurchase()
   ↓
4. Frontend: createCreditPurchaseCheckout(10.00) API call
   ↓
5. Backend: POST /api/v2/payments/credits/create-checkout
   ↓
6. Backend: StripeService.create_credit_purchase_checkout()
   - Calculates credits: 10.00 * 10 = 100 credits
   - Creates Stripe checkout session ($10)
   - Sets success_url and cancel_url
   ↓
7. Backend: Returns checkout_url
   ↓
8. Frontend: window.location.href = checkout_url
   ↓
9. User redirected to Stripe Checkout
   ↓
10. User completes payment
    ↓
11. Stripe sends webhook: checkout.session.completed
    ↓
12. Backend: Processes webhook
    - Creates PaymentTransaction
    - Grants 100 credits via _grant_credits()
    ↓
13. Stripe redirects to: /payment/success?session_id=cs_...
    ↓
14. Frontend: Shows success, refreshes balance
```

### Flow 4: Recipe Run with Credit Deduction

```
1. User clicks "Run Recipe" button
   ↓
2. Frontend: Calls POST /api/v1/recipe_new
   ↓
3. Backend: recipe_new endpoint
   ↓
4. Backend: Estimates execution time (e.g., 5 minutes)
   ↓
5. Backend: Calculates required credits: 5 * 10 = 50 credits
   ↓
6. Backend: CreditService.deduct_credits()
   - Checks if balance >= 50
   - If insufficient: Returns 400 error
   - If sufficient: Deducts 50 credits
   - Creates CreditTransaction (type="recipe_run")
   ↓
7. Backend: Starts recipe execution
   ↓
8a. If recipe succeeds:
    - Returns results
    - Credits already deducted (no refund)
    
8b. If recipe fails:
    - CreditService.refund_credits(50)
    - Returns error
    - Credits refunded to user
```

---

## 🗄️ Database Models

### UserSubscription Table

```sql
CREATE TABLE user_subscriptions (
    id UUID PRIMARY KEY,
    user_id UUID REFERENCES users(id),
    plan_type subscriptionplan,  -- 'free' or 'premium'
    status subscriptionstatus,    -- 'active', 'cancelled', 'expired'
    stripe_subscription_id VARCHAR,
    stripe_customer_id VARCHAR,
    stripe_price_id VARCHAR,
    started_at TIMESTAMP,
    expires_at TIMESTAMP,
    cancelled_at TIMESTAMP,
    credits_granted INTEGER,
    is_free_plan_activated BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);
```

### CreditBalance Table

```sql
CREATE TABLE credit_balances (
    id UUID PRIMARY KEY,
    user_id UUID REFERENCES users(id) UNIQUE,
    balance INTEGER DEFAULT 0,
    total_earned INTEGER DEFAULT 0,
    total_spent INTEGER DEFAULT 0,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);
```

### CreditTransaction Table

```sql
CREATE TABLE credit_transactions (
    id UUID PRIMARY KEY,
    credit_balance_id UUID REFERENCES credit_balances(id),
    user_id UUID REFERENCES users(id),
    transaction_type transactiontype,  -- 'subscription_grant', 'manual_purchase', 'recipe_run', etc.
    amount INTEGER,                    -- Positive for credits added, negative for deducted
    balance_before INTEGER,
    balance_after INTEGER,
    recipe_id UUID,
    payment_id UUID REFERENCES payment_transactions(id),
    subscription_id UUID REFERENCES user_subscriptions(id),
    description VARCHAR,
    extra_metadata JSON,
    created_at TIMESTAMP
);
```

### PaymentTransaction Table

```sql
CREATE TABLE payment_transactions (
    id UUID PRIMARY KEY,
    user_id UUID REFERENCES users(id),
    stripe_payment_intent_id VARCHAR,
    stripe_checkout_session_id VARCHAR,
    stripe_customer_id VARCHAR,
    amount DECIMAL(10,2),
    currency VARCHAR DEFAULT 'usd',
    status paymentstatus,  -- 'completed', 'pending', 'failed'
    payment_type VARCHAR,  -- 'subscription' or 'credits'
    description VARCHAR,
    extra_metadata JSON,
    created_at TIMESTAMP,
    updated_at TIMESTAMP
);
```

---

## 🔌 API Endpoints

### Subscriptions

| Method | Endpoint | Description | Auth Required |
|--------|----------|-------------|---------------|
| POST | `/api/v2/subscriptions/free/activate` | Activate free plan | Yes |
| POST | `/api/v2/subscriptions/premium/create-checkout` | Create premium checkout | Yes |
| GET | `/api/v2/subscriptions/status` | Get subscription status | Yes |
| GET | `/api/v2/subscriptions/credits/balance` | Get credit balance | Yes |
| GET | `/api/v2/subscriptions/credits/transactions` | Get transaction history | Yes |

### Payments

| Method | Endpoint | Description | Auth Required |
|--------|----------|-------------|---------------|
| POST | `/api/v2/payments/credits/create-checkout` | Create credit purchase checkout | Yes |
| POST | `/api/v2/payments/webhook` | Stripe webhook endpoint | No (signature validation) |

---

## ⚙️ Configuration & Setup

### Backend Environment Variables

Add to `.env` file:

```bash
# Stripe Configuration
STRIPE_SECRET_KEY=sk_test_...                    # Stripe secret key
STRIPE_PUBLISHABLE_KEY=pk_test_...               # Stripe publishable key (for frontend if needed)
STRIPE_WEBHOOK_SECRET=whsec_...                  # Webhook signing secret
STRIPE_PREMIUM_PLAN_PRICE_ID=price_...           # Optional: if using Stripe products
STRIPE_CREDIT_PRICE_ID=price_...                 # Optional: if using Stripe products

# Frontend URL (for Stripe redirects)
FRONTEND_URL=https://velolab.io                  # Your frontend domain
```

### Frontend Environment Variables

Add to `.env.local`:

```bash
NEXT_PUBLIC_API_URL=https://your-backend-url.com
```

### Stripe Dashboard Setup

1. **Create Products:**
   - Premium Plan: $20 one-time payment
   - Credits: $1 per 10 credits (or use dynamic pricing)

2. **Configure Webhook:**
   - URL: `https://your-backend-url.com/api/v2/payments/webhook`
   - Events to listen for:
     - `checkout.session.completed`
     - `payment_intent.succeeded`
     - `payment_intent.payment_failed`

3. **Get Webhook Secret:**
   - After creating webhook, copy the "Signing secret"
   - Add to backend `.env` as `STRIPE_WEBHOOK_SECRET`

---

## 🧪 Testing Guide

### Test 1: Free Plan Activation

**Steps:**
1. Log in to frontend
2. Go to `/settings` → "Subscriptions & Credits"
3. Click "Activate Free Plan"
4. **Expected:** Success message, balance shows 100 credits

**Backend Check:**
```sql
SELECT * FROM user_subscriptions WHERE plan_type = 'free';
SELECT * FROM credit_balances WHERE user_id = '...';
SELECT * FROM credit_transactions WHERE transaction_type = 'subscription_grant';
```

### Test 2: Premium Subscription

**Steps:**
1. Click "Upgrade to Premium"
2. Use Stripe test card: `4242 4242 4242 4242`
3. Complete payment
4. **Expected:** Redirects to success page, balance shows +600 credits

**Backend Check:**
```sql
SELECT * FROM payment_transactions WHERE payment_type = 'subscription';
SELECT * FROM user_subscriptions WHERE plan_type = 'premium';
SELECT * FROM credit_transactions WHERE amount = 600;
```

### Test 3: Manual Credit Purchase

**Steps:**
1. Enter $10 in credit purchase form
2. Click "Purchase Credits"
3. Complete payment with test card
4. **Expected:** 100 credits added to balance

**Backend Check:**
```sql
SELECT * FROM payment_transactions WHERE payment_type = 'credits';
SELECT * FROM credit_transactions WHERE amount = 100;
```

### Test 4: Recipe Run Credit Deduction

**Steps:**
1. Ensure user has credits (e.g., 100)
2. Run a recipe
3. **Expected:** Credits deducted (10 per minute)
4. Check transaction history

**Backend Check:**
```sql
SELECT * FROM credit_transactions WHERE transaction_type = 'recipe_run';
SELECT balance FROM credit_balances WHERE user_id = '...';
```

### Test Cards (Stripe Test Mode)

- **Success:** `4242 4242 4242 4242`
- **Decline:** `4000 0000 0000 0002`
- **3D Secure:** `4000 0025 0000 3155`

---

## 🐛 Troubleshooting

### Issue: 401 Unauthorized on API Calls

**Symptoms:** API calls return 401 error

**Solutions:**
1. Check if user is logged in
2. Verify token in browser localStorage/cookies
3. Try logging out and logging back in
4. Check backend logs for authentication errors

### Issue: 404 on Payment Success Page

**Symptoms:** After payment, redirects to 404 page

**Solutions:**
1. Check `FRONTEND_URL` in backend `.env` (must include `https://`)
2. Verify frontend route exists: `/src/app/payment/success/page.tsx`
3. Rebuild frontend if using production build
4. Check Stripe checkout session `success_url` in Stripe dashboard

### Issue: Credits Not Added After Payment

**Symptoms:** Payment succeeds but credits not added

**Solutions:**
1. Check webhook logs in backend
2. Verify webhook secret is correct
3. Check Stripe dashboard → Webhooks → See event logs
4. Verify webhook endpoint is accessible (not blocked by firewall)
5. Check database for `payment_transactions` and `credit_transactions` records

### Issue: Webhook Signature Validation Fails

**Symptoms:** Backend logs show "Invalid signature"

**Solutions:**
1. Verify `STRIPE_WEBHOOK_SECRET` in `.env` matches Stripe dashboard
2. Ensure webhook endpoint receives raw request body (not parsed JSON)
3. Check if using ngrok or similar - webhook secret might be different

### Issue: Insufficient Credits Error

**Symptoms:** Recipe run fails with "Insufficient credits"

**Solutions:**
1. Check user's credit balance
2. Purchase more credits or upgrade to premium
3. Verify credit deduction logic (10 credits per minute)

---

## 📁 Code Structure

### Backend Structure

```
velo-be/
├── Velo/
│   ├── app/
│   │   ├── database/
│   │   │   └── models.py              # Database models
│   │   ├── services/
│   │   │   ├── stripe_service.py      # Stripe integration
│   │   │   └── credit_service.py     # Credit management
│   │   ├── api/
│   │   │   └── endpoints/
│   │   │       ├── subscriptions.py   # Subscription endpoints
│   │   │       ├── payments.py         # Payment endpoints & webhooks
│   │   │       ├── recipe_new.py      # Recipe run (with credit deduction)
│   │   │       └── update_recipe.py   # Recipe update (with credit deduction)
│   │   └── config.py                  # Settings (includes Stripe config)
│   └── ...
└── alembic/
    └── versions/
        └── 67bcca586d69_...py         # Migration for payment models
```

### Frontend Structure

```
velo-fe/
├── src/
│   ├── app/
│   │   ├── settings/
│   │   │   └── page.tsx               # Settings page (includes subscriptions)
│   │   └── payment/
│   │       ├── success/
│   │       │   └── page.tsx           # Payment success page
│   │       └── cancel/
│   │           └── page.tsx           # Payment cancel page
│   ├── components/
│   │   └── subscriptions/
│   │       ├── SubscriptionSection.tsx
│   │       ├── SubscriptionCard.tsx
│   │       ├── CreditPurchase.tsx
│   │       ├── CreditBalanceCard.tsx
│   │       └── CreditTransactionsTable.tsx
│   ├── lib/
│   │   └── api/
│   │       └── backend/
│   │           ├── subscriptions/
│   │           │   └── index.ts       # Subscription API functions
│   │           └── payments/
│   │               └── index.ts       # Payment API functions
│   ├── store/
│   │   └── subscriptionStore.ts       # Zustand store
│   └── ...
└── package.json                        # Includes @stripe/stripe-js
```

---

## 🔑 Key Concepts Explained

### 1. Stripe Checkout Sessions

**What it is:** Stripe-hosted payment page

**Why we use it:**
- No PCI compliance needed (Stripe handles card data)
- Secure payment processing
- Mobile-friendly
- Handles payment methods automatically

**How it works:**
1. Backend creates checkout session with `stripe.checkout.Session.create()`
2. Returns `checkout_url`
3. Frontend redirects user to this URL
4. User completes payment on Stripe's page
5. Stripe redirects back to our `success_url`

### 2. Webhooks

**What it is:** Stripe sends HTTP POST requests to our backend when events occur

**Why we use it:**
- Payment processing is asynchronous
- We can't rely on user returning to success page
- Webhooks guarantee we process payments even if user closes browser

**How it works:**
1. User completes payment on Stripe
2. Stripe sends webhook to our endpoint
3. Backend validates webhook signature
4. Backend processes payment and grants credits
5. User sees success page (credits already added)

### 3. Credit System

**Credit Calculation:**
- Recipe run/update: 10 credits per minute
- Free plan: 100 credits (one-time)
- Premium plan: 600 credits (500 + 100 bonus)
- Manual purchase: 10 credits per $1

**Credit Flow:**
- **Earned:** Via subscriptions or purchases
- **Spent:** Via recipe runs/updates
- **Refunded:** If recipe fails

### 4. Database Transactions

**Why important:** Ensure data consistency

**Example:**
```python
async with db.begin():
    # Deduct credits
    balance.balance -= amount
    # Create transaction record
    transaction = CreditTransaction(...)
    db.add(transaction)
    # If any step fails, entire transaction rolls back
```

---

## 📝 Common Tasks for Developers

### Adding a New Subscription Plan

1. **Update Enum:**
   ```python
   # models.py
   class SubscriptionPlan(str, Enum):
       FREE = "free"
       PREMIUM = "premium"
       ENTERPRISE = "enterprise"  # New plan
   ```

2. **Add to Stripe Service:**
   ```python
   # stripe_service.py
   ENTERPRISE_PLAN_PRICE = 50.00
   ENTERPRISE_PLAN_CREDITS = 1500
   
   async def create_enterprise_subscription(user, db):
       # Similar to create_premium_subscription
   ```

3. **Add API Endpoint:**
   ```python
   # subscriptions.py
   @router.post("/api/v2/subscriptions/enterprise/create-checkout")
   ```

4. **Add Frontend Component:**
   - Update `SubscriptionCard.tsx` to show enterprise plan
   - Add API function in `subscriptions/index.ts`

### Changing Credit Rates

**Example:** Change from 10 credits/minute to 5 credits/minute

1. **Update Constant:**
   ```python
   # credit_service.py
   CREDITS_PER_MINUTE = 5  # Changed from 10
   ```

2. **Update Recipe Endpoints:**
   ```python
   # recipe_new.py
   required_credits = estimated_minutes * CREDITS_PER_MINUTE
   ```

### Adding Credit Bonuses

**Example:** Give 50 bonus credits for first purchase

1. **Update Grant Function:**
   ```python
   # stripe_service.py
   async def _grant_credits(...):
       # Check if first purchase
       if is_first_purchase:
           amount += 50  # Bonus
       # Grant credits
   ```

---

## 🎓 Learning Resources

### Stripe Documentation
- [Stripe Checkout](https://stripe.com/docs/payments/checkout)
- [Stripe Webhooks](https://stripe.com/docs/webhooks)
- [Stripe Testing](https://stripe.com/docs/testing)

### Code References
- Backend: `Velo/app/services/stripe_service.py`
- Frontend: `src/components/subscriptions/`
- API: `Velo/app/api/endpoints/subscriptions.py`

---

## ✅ Checklist for New Developers

- [ ] Understand database models (UserSubscription, CreditBalance, etc.)
- [ ] Understand Stripe checkout session flow
- [ ] Understand webhook processing
- [ ] Understand credit deduction in recipes
- [ ] Know how to test with Stripe test cards
- [ ] Know how to check webhook logs
- [ ] Understand frontend state management (Zustand)
- [ ] Know how to debug authentication issues
- [ ] Understand payment success/cancel flows

---

## 📞 Support

If you encounter issues:

1. Check this guide first
2. Check backend logs for errors
3. Check Stripe dashboard for webhook events
4. Verify environment variables are set correctly
5. Test with Stripe test cards first
6. Check database records to verify data

---

**Last Updated:** November 2025
**Version:** 1.0

