---
name: Frontend Design
description: Design and polish beautiful, accessible user interfaces (layout, typography, color, spacing, components, responsive behavior) before or while implementing frontend code.
---

# Frontend Design

Use this skill when the task is to make an interface look better, create a
visual direction, redesign a screen, or review UI quality. The goal is a
coherent product, not a pile of decorative effects.

## Design workflow

1. **Understand the screen**: who uses it, what decision they make, what data
   matters most. Read the existing views/templates before proposing changes.
2. **Audit the current UI**: spacing, typography, color, hierarchy, density,
   empty states, loading states, error states, mobile behavior.
3. **Choose one direction** and state it in one sentence (for example:
   "calm industrial dashboard, strong data hierarchy, warm accent").
4. **Define tokens first**: a small palette, a type scale, spacing steps,
   radius, border, shadow. Reuse tokens everywhere.
5. **Implement** the smallest change that delivers the direction.
6. **Verify** at desktop and narrow widths, with real data, long labels,
   empty data, and error cases.
7. **Remove** anything that does not help the user decide or act.

## Visual rules

- Prefer **one accent color** used for primary actions, active state, and key
  metrics. Do not use five competing colors.
- Use a **type scale** such as 12 / 14 / 16 / 20 / 24 / 32 / 40. Body text
  should be readable at 14–16 px; avoid tiny gray text for important data.
- Use a **spacing scale** such as 4 / 8 / 12 / 16 / 24 / 32 / 48. Be generous
  around groups, tight inside groups.
- Put the most important number or action in the **top-left / first glance**
  area. A dashboard should answer one question in three seconds.
- Use **alignment and whitespace** before borders. Cards do not need a border
  and a shadow and a colored background at the same time.
- Use **semantic color** consistently: success, warning, danger, info. Do not
  use red for decoration.
- Tables: right-align numbers, left-align text, keep row height consistent,
  make the primary column scannable. Use `font-variant-numeric: tabular-nums`.
- Forms: label above field, helper text below, error next to the field, one
  clear primary button.
- Empty states: explain what the screen is for and give one action.
- Loading states: skeletons or a clear spinner, not a blank page.
- Avoid the generic "AI landing page" look: huge gradients, floating blobs,
  random glassmorphism, excessive rounded cards, emoji icons. Use a product
  language that fits the domain.

## Accessibility and quality

- Contrast: normal text at least 4.5:1; large text at least 3:1.
- Never rely on color alone; pair it with text, an icon, or a badge label.
- Keyboard: every action reachable by Tab, visible focus ring, no keyboard trap.
- Touch targets at least 40×40 px.
- Use real content, not lorem ipsum, when testing layout.
- Respect `prefers-reduced-motion` for animations.
- Use semantic HTML (`button`, `label`, `table`, headings in order).

## Deliverable

When proposing or implementing a design, include:

- the chosen direction in one sentence;
- the token values (palette, type scale, spacing);
- the files changed;
- what was verified (desktop, mobile, empty state, long content);
- any remaining visual debt.

Do not invent brand assets. If a logo or brand color exists, use it; otherwise
choose a restrained neutral system with a single accent.
