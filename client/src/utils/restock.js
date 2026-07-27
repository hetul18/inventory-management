// Restocking recommendation logic.
// Pure functions of (forecasts, budget) so they can run on every slider `input`
// event without a round trip to the server.

const TREND_RANK = { increasing: 0, stable: 1, decreasing: 2 }

// Candidates eligible for restocking: a positive shortfall and a known unit cost.
// Sorted by trend urgency first (increasing demand before stable), then by how
// severe the shortfall is relative to current demand, then SKU for stability.
function buildCandidates(forecasts) {
  return forecasts
    .filter(f => f.forecasted_demand - f.current_demand > 0 && f.unit_cost > 0)
    .map(f => {
      const shortfall = f.forecasted_demand - f.current_demand
      const urgency = f.current_demand > 0 ? shortfall / f.current_demand : Infinity
      return {
        item_sku: f.item_sku,
        item_name: f.item_name,
        current_demand: f.current_demand,
        forecasted_demand: f.forecasted_demand,
        trend: f.trend,
        unit_cost: f.unit_cost,
        lead_time_days: f.lead_time_days,
        shortfall,
        urgency,
        subtotalCents: Math.round(shortfall * f.unit_cost * 100)
      }
    })
    .sort((a, b) => {
      const trendDiff = (TREND_RANK[a.trend] ?? 1) - (TREND_RANK[b.trend] ?? 1)
      if (trendDiff !== 0) return trendDiff
      if (b.urgency !== a.urgency) return b.urgency - a.urgency
      return a.item_sku.localeCompare(b.item_sku)
    })
}

// Whole items only. Skip an unaffordable item and keep going so cheap,
// lower-priority items still get funded when an earlier expensive one blows the budget.
export function recommendRestock(forecasts, budget) {
  const candidates = buildCandidates(forecasts)
  const budgetCents = Math.round(budget * 100)
  let remainingCents = budgetCents

  return candidates.map(c => {
    const selected = c.subtotalCents <= remainingCents
    if (selected) remainingCents -= c.subtotalCents
    return { ...c, selected }
  })
}

// Slider bounds derived from the data rather than hardcoded, so the right edge
// always means "fund everything" regardless of how the forecast data changes.
export function getBudgetBounds(forecasts, step = 50) {
  const candidates = buildCandidates(forecasts)
  const fullPlanCents = candidates.reduce((sum, c) => sum + c.subtotalCents, 0)
  const fullPlan = fullPlanCents / 100

  const max = Math.ceil(fullPlan / step) * step
  const defaultBudget = Math.round((fullPlan / 2) / step) * step

  return { min: 0, max, step, default: defaultBudget, fullPlan }
}
