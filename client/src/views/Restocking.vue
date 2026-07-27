<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
      <p class="ignores-filters-note">{{ t('restocking.ignoresFilters') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget.title') }}</h3>
          <div class="budget-readout">{{ formatMoney(budget) }}</div>
        </div>

        <input
          type="range"
          class="budget-slider"
          :min="bounds.min"
          :max="bounds.max"
          :step="bounds.step"
          v-model.number="budget"
          :style="{ '--fill': fillPercent + '%' }"
        />

        <div class="budget-scale">
          <span>{{ formatMoney(bounds.min) }}</span>
          <span>{{ t('restocking.budget.full') }}: {{ formatMoney(bounds.fullPlan) }}</span>
          <span>{{ t('restocking.budget.max') }}: {{ formatMoney(bounds.max) }}</span>
        </div>

        <div class="budget-meter">
          <div class="budget-meter-fill" :style="{ width: meterPercent + '%' }"></div>
        </div>
        <div class="budget-meter-labels">
          <span>{{ t('restocking.budget.allocated') }}: {{ formatMoney(totalCost) }}</span>
          <span>{{ t('restocking.budget.remaining') }}: {{ formatMoney(budgetRemaining) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.stats.itemsSelected') }}</div>
          <div class="stat-value">{{ selectedItems.length }} / {{ recommendations.length }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.stats.unitsToOrder') }}</div>
          <div class="stat-value">{{ unitsToOrder }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.stats.totalCost') }}</div>
          <div class="stat-value">{{ formatMoney(totalCost) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.stats.budgetRemaining') }}</div>
          <div class="stat-value">{{ formatMoney(budgetRemaining) }}</div>
        </div>
      </div>

      <div v-if="recommendations.length === 0" class="card">
        <p class="empty-state">{{ t('restocking.submit.noRestockNeeded') }}</p>
      </div>

      <template v-else>
        <div class="card">
          <div class="card-header">
            <h3 class="card-title">{{ t('restocking.recommendations.title') }}</h3>
          </div>

          <p v-if="showBelowCheapestHint" class="below-cheapest-hint">
            {{ t('restocking.submit.belowCheapest', { cost: formatMoney(cheapestCost) }) }}
          </p>

          <div class="table-container">
            <table>
              <thead>
                <tr>
                  <th>{{ t('restocking.table.sku') }}</th>
                  <th>{{ t('restocking.table.itemName') }}</th>
                  <th>{{ t('restocking.table.currentDemand') }}</th>
                  <th>{{ t('restocking.table.forecastedDemand') }}</th>
                  <th>{{ t('restocking.table.shortfall') }}</th>
                  <th>{{ t('restocking.table.unitCost') }}</th>
                  <th>{{ t('restocking.table.subtotal') }}</th>
                  <th>{{ t('restocking.table.leadTime') }}</th>
                  <th>{{ t('restocking.table.status') }}</th>
                </tr>
              </thead>
              <!--
                Rows are keyed by SKU and never reordered as the budget changes -
                recommendRestock() only flips `selected`, it doesn't re-sort. This
                keeps rows stable under the user's cursor while dragging the slider.
              -->
              <tbody>
                <tr v-for="rec in recommendations" :key="rec.item_sku" :class="{ 'row-excluded': !rec.selected }">
                  <td><strong>{{ rec.item_sku }}</strong></td>
                  <td>{{ rec.item_name }}</td>
                  <td>{{ rec.current_demand }}</td>
                  <td>{{ rec.forecasted_demand }}</td>
                  <td>{{ rec.shortfall }}</td>
                  <td>{{ formatMoney(rec.unit_cost) }}</td>
                  <td>{{ formatMoney(rec.subtotalCents / 100) }}</td>
                  <td>{{ rec.lead_time_days }}</td>
                  <td>
                    <span :class="['badge', rec.selected ? 'success' : 'warning']">
                      {{ rec.selected ? t('restocking.itemStatus.selected') : t('restocking.itemStatus.overBudget') }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <h3 class="card-title">{{ t('restocking.submit.title') }}</h3>
          </div>

          <div v-if="!submittedOrder">
            <p class="submit-summary">
              {{ t('restocking.submit.summary', { count: selectedItems.length, total: formatMoney(totalCost), days: maxLeadTime }) }}
            </p>
            <p v-if="submitError" class="error">{{ submitError }}</p>
            <button class="submit-btn" :disabled="!canSubmit" @click="submitOrder">
              {{ t('restocking.submit.button') }}
            </button>
          </div>

          <div v-else>
            <div class="success-banner">
              {{ t('restocking.submit.success', {
                orderNumber: submittedOrder.order_number,
                count: submittedOrder.items.length,
                total: formatMoney(submittedOrder.total_value),
                days: submittedOrder.lead_time_days
              }) }}
            </div>
            <div class="post-submit-actions">
              <button class="secondary-btn" @click="startNewPlan">{{ t('restocking.submit.newPlan') }}</button>
              <router-link to="/orders" class="view-orders-link">{{ t('orders.title') }}</router-link>
            </div>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { recommendRestock, getBudgetBounds } from '../utils/restock'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency } = useI18n()

    // This view deliberately does NOT use useFilters(). The demand-forecast
    // SKUs barely overlap inventory.json, so intersecting with any active
    // global warehouse/category filter (as Demand.vue does) would collapse
    // the recommendation list to 0-1 rows. Restocking always plans off the
    // full forecast; FilterBar still renders globally, it's just ignored here.
    const currencySymbol = computed(() => {
      return currentCurrency.value === 'JPY' ? '¥' : '$'
    })

    const loading = ref(true)
    const error = ref(null)
    const allForecasts = ref([])
    const budget = ref(0)

    const bounds = computed(() => getBudgetBounds(allForecasts.value))

    // Pure, synchronous function over already-fetched data - safe to run on
    // every slider `input` event (which can fire dozens of times per drag)
    // with no network round trip or debounce needed.
    const recommendations = computed(() => recommendRestock(allForecasts.value, budget.value))
    const selectedItems = computed(() => recommendations.value.filter(rec => rec.selected))

    const unitsToOrder = computed(() => selectedItems.value.reduce((sum, rec) => sum + rec.shortfall, 0))
    const totalCostCents = computed(() => selectedItems.value.reduce((sum, rec) => sum + rec.subtotalCents, 0))
    const totalCost = computed(() => totalCostCents.value / 100)
    const budgetRemaining = computed(() => budget.value - totalCost.value)

    const fillPercent = computed(() => {
      if (bounds.value.max <= bounds.value.min) return 0
      return ((budget.value - bounds.value.min) / (bounds.value.max - bounds.value.min)) * 100
    })
    const meterPercent = computed(() => {
      if (budget.value <= 0) return 0
      return Math.min(100, (totalCost.value / budget.value) * 100)
    })

    const cheapestCost = computed(() => {
      if (recommendations.value.length === 0) return null
      return Math.min(...recommendations.value.map(rec => rec.subtotalCents)) / 100
    })
    const showBelowCheapestHint = computed(() => {
      return selectedItems.value.length === 0 && cheapestCost.value !== null && budget.value < cheapestCost.value
    })

    const maxLeadTime = computed(() => {
      if (selectedItems.value.length === 0) return 0
      return Math.max(...selectedItems.value.map(rec => rec.lead_time_days))
    })

    const formatMoney = (amount) => {
      return currencySymbol.value + Number(amount).toLocaleString(undefined, {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
      })
    }

    const submitting = ref(false)
    const submittedOrder = ref(null)
    const submitError = ref(null)

    // Guards both the button's :disabled and the handler's own early return,
    // covering a double-click within the same tick or Enter-key repeat.
    const canSubmit = computed(() => {
      return selectedItems.value.length > 0 && !submitting.value && !submittedOrder.value
    })

    const submitOrder = async () => {
      if (!canSubmit.value) return
      submitting.value = true
      submitError.value = null
      try {
        const payload = {
          items: selectedItems.value.map(rec => ({ item_sku: rec.item_sku, quantity: rec.shortfall })),
          budget: budget.value
        }
        submittedOrder.value = await api.createRestockOrder(payload)
      } catch (err) {
        // Separate ref from the page-level `error` so a failed submit doesn't
        // wipe out the chosen budget or the already-loaded forecast data.
        submitError.value = t('restocking.submit.error')
        console.error(err)
      } finally {
        submitting.value = false
      }
    }

    const startNewPlan = () => {
      submittedOrder.value = null
      submitError.value = null
    }

    const loadForecasts = async () => {
      try {
        loading.value = true
        error.value = null
        allForecasts.value = await api.getDemandForecasts()
        // Bounds depend on the fetched data, so the budget must be seeded
        // here (after resolution) rather than at ref() declaration time -
        // seeding earlier would clamp to whatever min/max the range input
        // happened to start with.
        budget.value = bounds.value.default
      } catch (err) {
        error.value = 'Failed to load demand forecasts: ' + err.message
      } finally {
        loading.value = false
      }
    }

    onMounted(loadForecasts)

    return {
      t,
      currencySymbol,
      loading,
      error,
      budget,
      bounds,
      recommendations,
      selectedItems,
      unitsToOrder,
      totalCost,
      budgetRemaining,
      fillPercent,
      meterPercent,
      cheapestCost,
      showBelowCheapestHint,
      maxLeadTime,
      formatMoney,
      submitting,
      submittedOrder,
      submitError,
      canSubmit,
      submitOrder,
      startNewPlan
    }
  }
}
</script>

<style scoped>
.ignores-filters-note {
  font-size: 0.813rem;
  color: #94a3b8;
  font-style: italic;
  margin-top: 0.25rem;
}

.budget-readout {
  font-size: 1.75rem;
  font-weight: 700;
  color: #0f172a;
  font-variant-numeric: tabular-nums;
}

/* `appearance: none` must be applied to both the input and its thumb
   pseudo-element below, or Chrome ignores the custom thumb styling. */
.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 8px;
  border-radius: 999px;
  /* WebKit has no ::-webkit-slider-progress, so the filled portion is
     painted with a hard-stop gradient driven by the --fill custom
     property instead of a separate progress element. */
  background: linear-gradient(to right, #3b82f6 0%, #3b82f6 var(--fill), #e2e8f0 var(--fill), #e2e8f0 100%);
  outline: none;
  cursor: pointer;
  margin: 0.75rem 0;
}

/* WebKit and Gecko thumb selectors must stay in separate rules - a combined
   selector list is invalid in both engines and drops the whole rule. */
.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  appearance: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #3b82f6;
  border: none;
  cursor: pointer;
  transition: background 0.15s ease;
}

.budget-slider::-webkit-slider-thumb:hover {
  background: #2563eb;
}

.budget-slider:focus::-webkit-slider-thumb {
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.25);
}

.budget-slider::-moz-range-thumb {
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: #3b82f6;
  border: none;
  cursor: pointer;
  transition: background 0.15s ease;
}

.budget-slider::-moz-range-thumb:hover {
  background: #2563eb;
}

.budget-slider:focus::-moz-range-thumb {
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.25);
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
  margin-bottom: 1rem;
}

.budget-meter {
  height: 8px;
  border-radius: 999px;
  background: #f1f5f9;
  overflow: hidden;
}

.budget-meter-fill {
  height: 100%;
  background: #3b82f6;
  transition: width 0.15s ease;
}

.budget-meter-labels {
  display: flex;
  justify-content: space-between;
  font-size: 0.813rem;
  color: #64748b;
  margin-top: 0.5rem;
}

.empty-state {
  text-align: center;
  padding: 2rem;
  color: #64748b;
  font-size: 0.938rem;
}

.below-cheapest-hint {
  background: #fffbeb;
  border: 1px solid #fde68a;
  color: #92400e;
  padding: 0.75rem 1rem;
  border-radius: 8px;
  font-size: 0.875rem;
  margin-bottom: 1rem;
}

/* Dim the <td> cells rather than the <tr> - opacity on a row creates a
   stacking-context bug under border-collapse: collapse in some browsers. */
.row-excluded td {
  opacity: 0.45;
}

.submit-summary {
  color: #334155;
  font-size: 0.938rem;
  margin-bottom: 1rem;
}

.submit-btn {
  padding: 0.75rem 1.75rem;
  background: #3b82f6;
  color: white;
  border: none;
  border-radius: 8px;
  font-weight: 600;
  font-size: 0.938rem;
  cursor: pointer;
  transition: background 0.15s ease;
}

.submit-btn:hover:not(:disabled) {
  background: #2563eb;
}

.submit-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* Mirrors .error's box shape/padding/border-radius with the success palette. */
.success-banner {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin: 1rem 0;
  font-size: 0.938rem;
}

.post-submit-actions {
  display: flex;
  align-items: center;
  gap: 1rem;
}

.secondary-btn {
  padding: 0.75rem 1.5rem;
  background: #f1f5f9;
  color: #475569;
  border: none;
  border-radius: 8px;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.15s ease;
}

.secondary-btn:hover {
  background: #e2e8f0;
}

.view-orders-link {
  color: #3b82f6;
  font-weight: 600;
  font-size: 0.875rem;
  text-decoration: none;
}

.view-orders-link:hover {
  text-decoration: underline;
}
</style>
