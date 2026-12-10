<template>
  <Sheet :open="open" :title="t('Mark as paid')" :message="t('Record rent you received outside the app, in cash or by transfer. The whole amount left to pay is settled.')" @update:open="emit('update:open', $event)">
    <label for="paid-on" class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Payment date') }}</label>
    <input id="paid-on" v-model="paidOn" type="date" required :min="invoice.postingDate" :max="today()" :disabled="busy" class="field mb-4" />
    <label for="paid-ref" class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Reference (optional)') }}</label>
    <input id="paid-ref" v-model="reference" type="text" :maxlength="REFERENCE_MAX" :disabled="busy" :placeholder="t('For example: the MoMo transfer number')" class="field" />
    <template #actions>
      <Btn :disabled="busy" :label="t('Cancel')" @click="emit('update:open', false)" />
      <Btn variant="brand" icon="lucide-check" :loading="busy" :disabled="!paidOn" :label="t('Confirm {0}', money(invoice.outstanding))" @click="confirm" />
    </template>
  </Sheet>
</template>

<script setup>
import { ref } from 'vue'
import { toast } from 'frappe-ui'
import Sheet from './Sheet.vue'
import Btn from './Btn.vue'
import { post } from '@/api'
import { money, today } from '@/format'
import { t } from '@/i18n'

const props = defineProps({ open: Boolean, invoice: { type: Object, required: true } })
const emit = defineEmits(['update:open', 'paid'])
// Payment Entry.reference_no is a Data field
const REFERENCE_MAX = 140
const paidOn = ref(today())
const reference = ref('')
const busy = ref(false)

async function confirm() {
  busy.value = true
  try {
    await post('mark_invoice_paid', { name: props.invoice.id, posting_date: paidOn.value, reference: reference.value.trim() })
    toast.success(t('Invoice marked as paid'))
    emit('update:open', false)
    emit('paid')
  } catch (e) {
    toast.error(e.message)
  } finally {
    busy.value = false
  }
}
</script>
