# Backend Refactoring Skill (FastAPI / Python)

---

## 1. Core Objective

Refactor legacy backend code into a clean, modular architecture.

PRIMARY GOAL:
Improve readability, maintainability, and testability WITHOUT changing:
- Business logic
- API signatures
- Database schema
- External behavior

---

## 2. Architecture Rules (STRICT DIRECTIONAL FLOW)

Enforce ONE-WAY dependency flow:

routers → services → repositories → models

### Layer Responsibilities

- routers/ → HTTP layer only (FastAPI, Depends, status codes)
- services/ → business logic only (no DB calls directly)
- repositories/ → database access only (CRUD / queries)
- models/ → ORM definitions
- schemas/ → Pydantic request/response models
- dependencies/ → FastAPI dependencies
- utils/ → pure helper functions (no side effects)

🚫 Reverse dependencies are NOT allowed.

---

## 3. Refactoring Workflow (MANDATORY)

### Phase 0 — Structural Map (ONLY if function > 500 lines)

Before any analysis:

- List all top-level variables
- Identify “traveling variables” (used across function)
- Identify all exit points (return / raise)
- Build internal call flow
- Detect side effects (DB writes, external API calls)

STOP after this phase and wait for confirmation.

---

### Phase 1 — Functional Analysis

- Explain function in 5–10 bullet points
- Identify responsibilities
- Highlight side effects clearly

---

### Phase 2 — Schema Inference (SAFE MODE)

- Infer request/response shapes from code usage
- Create Pydantic models as PROPOSALS only
- Mark them clearly:

⚠️ INFERRED - NEED CONFIRMATION

---

### Phase 3 — Decomposition Plan

- Identify helper functions (_validate_x, _build_y)
- Identify service layer logic
- Identify repository layer logic

If function > 300 lines:
➡ STOP and wait for confirmation

---

### Phase 4 — Incremental Execution

- Refactor ONE block at a time
- Extract function → replace call → verify behavior
- Never refactor full function in one step

---

## 4. Technical Standards

### Type Safety
- All functions must have type hints
- Avoid untyped dicts in services

### Async Rules
- Preserve async/await consistency
- Do not convert async DB calls into sync

### Dependency Injection
- Depends() ONLY in routers
- Services receive plain parameters only

### Pydantic Rules
- Use Pydantic v2 style where possible
- Use schemas only at API boundaries

---

## 5. Service Layer Rules

- No DB access inside services
- Services orchestrate repositories only
- Services must NOT depend on FastAPI objects

---

## 6. Repository Layer Rules

- Only database queries allowed
- No business logic
- No external API calls

---

## 7. Error Handling Rules

- No bare except:
- Use explicit exceptions
- Domain errors → custom exception classes
- HTTPException ONLY in routers

---

## 8. Logging Rules

- Replace print() with logger
- No silent failures
- Log all external API failures

---

## 9. Naming Rules

- Boolean naming must be explicit:
  is_active, has_permission
- No abbreviations
- No magic numbers → move to constants.py

---

## 10. Safety Constraints (CRITICAL)

DO NOT:
- Break authentication flows (JWT / OAuth)
- Modify database schema behavior
- Change API response contracts
- Break transaction integrity (commit/rollback)
- Remove code without explicit confirmation

---

## 11. Output Format (STRICT)

Return ONLY:

1. Analysis
2. Structural Map (if required)
3. Decomposition Plan
4. Refactored Code (incremental only)
5. Risk Report

Optional:
- Schema Proposals (only if relevant)

---

## 12. Execution Rule

Always follow:

THINK → MAP → PLAN → EXECUTE

Never skip phases.
Never refactor without decomposition approval.