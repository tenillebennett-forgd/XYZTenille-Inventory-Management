<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div v-if="successMessage" class="banner banner-success" role="status">{{ successMessage }}</div>
      <div v-if="submitError" class="banner banner-error" role="alert">{{ submitError }}</div>

      <div class="card budget-card">
        <div class="budget-header">
          <label for="budget-slider" class="budget-label">{{ t('restocking.budget') }}</label>
          <span class="budget-value">{{ money(budget) }}</span>
        </div>
        <input
          id="budget-slider"
          v-model.number="budget"
          type="range"
          min="0"
          :max="maxBudget"
          :step="budgetStep"
          class="budget-slider"
          :style="{ '--fill': sliderFill }"
        />
        <div class="budget-scale">
          <span>{{ money(0) }}</span>
          <span>{{ money(maxBudget) }}</span>
        </div>
      </div>

      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ money(budget) }}</div>
        </div>
        <div class="stat-card warning">
          <div class="stat-label">{{ t('restocking.plannedSpend') }}</div>
          <div class="stat-value">{{ money(plannedSpend) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ money(remaining) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.items') }}</div>
          <div class="stat-value">{{ recommendation.length }}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ recommendation.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="recommendation.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="recommendation.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.supplier') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.growth') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.lineCost') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in recommendation" :key="item.item_sku">
                <td><strong>{{ item.item_sku }}</strong></td>
                <td>{{ translateProductName(item.item_name) }}</td>
                <td>{{ item.supplier_name }}</td>
                <td><span :class="['badge', item.trend]">{{ t(`trends.${item.trend}`) }}</span></td>
                <td class="num">+{{ item.growth.toFixed(1) }}%</td>
                <td class="num">{{ item.quantity.toLocaleString() }}</td>
                <td class="num">{{ money(item.unit_cost) }}</td>
                <td class="num"><strong>{{ money(item.lineCost) }}</strong></td>
                <td class="num">{{ t('restocking.days', { count: item.lead_time_days }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const forecasts = ref([])
    const inventoryItems = ref([])
    const budget = ref(0)
    const submitting = ref(false)
    const successMessage = ref('')
    const submitError = ref('')

    // Budget is held in USD (the API currency); formatCurrency converts for display
    const money = (amount) => formatCurrency(amount, currentCurrency.value)

    // Stock on hand by SKU; SKUs without an inventory record count as 0
    const onHandBySku = computed(() => {
      const map = {}
      for (const item of inventoryItems.value) map[item.sku] = item.quantity_on_hand
      return map
    })

    // Items that could ever be recommended, with the quantity needed to reach forecast demand
    const candidates = computed(() => {
      return forecasts.value
        .filter(f => f.trend !== 'decreasing' && f.forecasted_demand > f.current_demand)
        .map(f => {
          const onHand = onHandBySku.value[f.item_sku] || 0
          const quantity = Math.max(f.forecasted_demand - onHand, 0)
          return {
            ...f,
            quantity,
            lineCost: quantity * f.unit_cost,
            // current_demand > 0 is guaranteed by forecasted > current >= 0 only if non-zero; guard the division
            growth: f.current_demand > 0
              ? ((f.forecasted_demand - f.current_demand) / f.current_demand) * 100
              : 0
          }
        })
        .filter(c => c.quantity > 0)
        .sort((a, b) => b.growth - a.growth)
    })

    // Slider max: total cost of every candidate, rounded up to a step that suits its magnitude
    const budgetStep = computed(() => {
      const total = candidates.value.reduce((sum, c) => sum + c.lineCost, 0)
      if (total >= 100000) return 5000
      if (total >= 10000) return 500
      return 100
    })
    const maxBudget = computed(() => {
      const total = candidates.value.reduce((sum, c) => sum + c.lineCost, 0)
      return Math.max(Math.ceil(total / budgetStep.value) * budgetStep.value, budgetStep.value)
    })

    // Greedy fill: highest growth first; skip items that don't fit so cheaper ones still can
    const recommendation = computed(() => {
      let left = budget.value
      const picked = []
      for (const c of candidates.value) {
        if (c.lineCost <= left) {
          picked.push(c)
          left -= c.lineCost
        }
      }
      return picked
    })

    const plannedSpend = computed(() => recommendation.value.reduce((sum, i) => sum + i.lineCost, 0))
    const remaining = computed(() => Math.max(budget.value - plannedSpend.value, 0))
    const sliderFill = computed(() => `${maxBudget.value ? (budget.value / maxBudget.value) * 100 : 0}%`)

    const formatDate = (dateString) => {
      const d = new Date(dateString)
      if (isNaN(d.getTime())) return dateString
      return d.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric', month: 'short', day: 'numeric'
      })
    }

    const loadData = async () => {
      try {
        loading.value = true
        error.value = null
        const [demand, inventory] = await Promise.all([api.getDemandForecasts(), api.getInventory()])
        forecasts.value = demand
        inventoryItems.value = inventory
        // Default to roughly 40% of the maximum, snapped to the slider step
        budget.value = Math.round((maxBudget.value * 0.4) / budgetStep.value) * budgetStep.value
      } catch (err) {
        error.value = t('restocking.loadError') + ': ' + err.message
      } finally {
        loading.value = false
      }
    }

    const placeOrder = async () => {
      if (submitting.value || recommendation.value.length === 0) return
      submitting.value = true
      successMessage.value = ''
      submitError.value = ''
      try {
        const order = await api.createRestockingOrder({
          budget: budget.value,
          items: recommendation.value.map(i => ({
            item_sku: i.item_sku,
            item_name: i.item_name,
            quantity: i.quantity,
            unit_cost: i.unit_cost,
            lead_time_days: i.lead_time_days
          }))
        })
        successMessage.value = t('restocking.success', {
          orderNumber: order.order_number,
          leadTime: order.lead_time_days,
          delivery: formatDate(order.expected_delivery)
        })
      } catch (err) {
        submitError.value = t('restocking.error')
      } finally {
        // Always release the button, success or failure
        submitting.value = false
      }
    }

    onMounted(loadData)

    return {
      t, loading, error, budget, maxBudget, budgetStep, sliderFill, money,
      recommendation, plannedSpend, remaining, submitting, successMessage,
      submitError, placeOrder, translateProductName
    }
  }
}
</script>

<style scoped>
.budget-card {
  padding: 1.25rem 1.5rem;
  margin-bottom: 1.5rem;
}

.budget-header {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.75rem;
}

.budget-label {
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.budget-slider {
  -webkit-appearance: none;
  appearance: none;
  width: 100%;
  height: 6px;
  border-radius: 3px;
  outline: none;
  /* --fill is the percentage of the track left of the thumb */
  background: linear-gradient(to right, #0f172a var(--fill), #e2e8f0 var(--fill));
}

.budget-slider::-webkit-slider-thumb {
  -webkit-appearance: none;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 0 0 1px #0f172a;
  cursor: pointer;
}

.budget-slider::-moz-range-thumb {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #0f172a;
  border: 2px solid white;
  box-shadow: 0 0 0 1px #0f172a;
  cursor: pointer;
}

.budget-slider:focus-visible {
  outline: 2px solid #3b82f6;
  outline-offset: 4px;
}

.budget-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 0.5rem;
  font-size: 0.75rem;
  color: #64748b;
}

.num {
  text-align: right;
}

.place-order-btn {
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.5rem 1.25rem;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.banner {
  padding: 0.75rem 1rem;
  border-radius: 8px;
  margin-bottom: 1.25rem;
  font-size: 0.875rem;
  border: 1px solid;
}

.banner-success {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #166534;
}

.banner-error {
  background: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}
</style>
