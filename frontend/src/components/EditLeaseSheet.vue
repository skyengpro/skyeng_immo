<template>
  <Sheet :open="open" :title="t('Edit the lease')" :message="lease.terms.invoiced ? t('Invoices already issued stay as they are. The start date and the frequency can no longer change; to end the lease earlier, set its end date.') : t('To end the lease earlier, set its end date.')" @update:open="emit('update:open', $event)">
    <LeaseFields :terms="terms" :frequencies="lease.terms.frequencies" :currency="currency" :min-start="lease.terms.today" :lock-start="lease.terms.invoiced" :lock-rent="lease.terms.rent === null" :lock-frequency="lease.terms.invoiced || lease.terms.rent === null" :disabled="busy" />
    <p v-if="lease.terms.rent === null" class="mt-3 text-[12.5px] text-ink-mute">{{ t('The rent lines of this lease were set up by your property manager: ask them to change the rent or the frequency.') }}</p>
    <template #actions>
      <Btn :disabled="busy" :label="t('Cancel')" @click="emit('update:open', false)" />
      <Btn variant="brand" icon="lucide-check" :loading="busy" :disabled="!ready" :label="t('Save')" @click="submit" />
    </template>
  </Sheet>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { toast } from 'frappe-ui'
import Sheet from './Sheet.vue'
import Btn from './Btn.vue'
import LeaseFields from './LeaseFields.vue'
import { post } from '@/api'
import { session } from '@/session'
import { t } from '@/i18n'

const props = defineProps({ open: Boolean, lease: { type: Object, required: true } })
const emit = defineEmits(['update:open', 'saved'])
const busy = ref(false)
const terms = reactive({})
const currency = computed(() => session.currency || '')

watch(
  () => props.open,
  (open) => {
    if (!open) return
    const l = props.lease.terms
    Object.assign(terms, { startDate: l.startDate, endDate: l.endDate, frequency: l.frequency, rent: l.rent, deposit: l.deposit, noticePeriod: l.noticePeriod })
  },
  { immediate: true },
)

const ready = computed(() => !!(terms.startDate && terms.endDate && (props.lease.terms.rent === null || terms.rent > 0) && terms.noticePeriod !== '' && terms.noticePeriod !== null))

async function submit() {
  if (busy.value || !ready.value) return
  busy.value = true
  try {
    const lease = await post('update_lease', {
      name: props.lease.id,
      start_date: terms.startDate,
      end_date: terms.endDate,
      frequency: terms.frequency,
      // no single rent line: staff keep the rent, so none is sent
      rent: props.lease.terms.rent === null ? null : terms.rent,
      deposit: terms.deposit || 0,
      notice_period: terms.noticePeriod,
    })
    toast.success(t('Lease saved'))
    emit('update:open', false)
    emit('saved', lease)
  } catch (e) {
    toast.error(e.message)
  } finally {
    busy.value = false
  }
}
</script>
