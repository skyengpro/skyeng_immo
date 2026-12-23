<template>
  <!-- The lease terms a landlord sets: dates, payment frequency, monthly rent, deposit, notice period. -->
  <div class="grid grid-cols-2 gap-x-3 gap-y-4">
    <label class="block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Start date') }}</span>
      <input v-model="terms.startDate" type="date" required :min="lockStart ? undefined : minStart" :disabled="disabled || lockStart" class="field" />
    </label>
    <label class="block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('End date') }}</span>
      <input v-model="terms.endDate" type="date" required :min="terms.startDate" :disabled="disabled" class="field" />
    </label>
    <label class="col-span-2 block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Payment frequency') }}</span>
      <select v-model="terms.frequency" :disabled="disabled || lockFrequency" class="field">
        <option v-for="f in frequencies" :key="f" :value="f">{{ t(FREQUENCY_LABELS[f] || f) }}</option>
      </select>
    </label>
    <label class="block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Monthly rent ({0})', currency) }}</span>
      <input v-model.number="terms.rent" type="number" min="0" step="any" inputmode="decimal" required :disabled="disabled || lockRent" class="field" />
    </label>
    <label class="block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Deposit ({0})', currency) }}</span>
      <input v-model.number="terms.deposit" type="number" min="0" step="any" inputmode="decimal" :disabled="disabled" class="field" />
    </label>
    <label class="col-span-2 block">
      <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Notice period (days)') }}</span>
      <input v-model.number="terms.noticePeriod" type="number" min="0" max="365" step="1" inputmode="numeric" required :disabled="disabled" class="field" />
    </label>
  </div>
</template>

<script setup>
import { t } from '@/i18n'

// PropMS's frequencies, as stored on the lease line.
const FREQUENCY_LABELS = { Monthly: 'Monthly', 'Bi-Monthly': 'Every 2 months', Quarterly: 'Every 3 months', '6 months': 'Every 6 months', Annually: 'Yearly' }

defineProps({
  terms: { type: Object, required: true },
  frequencies: { type: Array, default: () => ['Monthly', 'Bi-Monthly', 'Quarterly', '6 months', 'Annually'] },
  currency: { type: String, default: '' },
  minStart: String,
  lockStart: Boolean,
  lockFrequency: Boolean,
  lockRent: Boolean,
  disabled: Boolean,
})
</script>
