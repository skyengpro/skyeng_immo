<template>
  <Sheet :open="open" :title="t('Add a tenant')" :message="form ? t('{0}: the lease starts its rent schedule, and the tenant gets an invitation by email.', form.property.displayName) : ''" @update:open="emit('update:open', $event)">
    <ErrorState v-if="error" :error="error" @retry="load" />
    <Skeleton v-else-if="!form" :rows="3" />
    <form v-else id="new-lease" class="space-y-5" novalidate @submit.prevent="submit">
      <Chips v-if="form.tenants.length" v-model="mode" :label="t('Tenant')" :options="[{ value: 'new', label: t('New tenant') }, { value: 'existing', label: t('One of my tenants') }]" />

      <label v-if="mode === 'existing'" class="block">
        <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Tenant') }}</span>
        <select v-model="customer" required :disabled="busy" class="field">
          <option value="" disabled>{{ t('Choose a tenant') }}</option>
          <option v-for="c in form.tenants" :key="c.id" :value="c.id">{{ c.name }}</option>
        </select>
      </label>
      <div v-else class="grid gap-4">
        <label class="block">
          <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Full name') }}</span>
          <input v-model="person.name" type="text" required maxlength="140" autocomplete="off" :disabled="busy" class="field" />
        </label>
        <label class="block">
          <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Email') }}</span>
          <input v-model="person.email" type="email" required autocomplete="off" inputmode="email" :disabled="busy" class="field" />
          <span class="mt-1 block text-[12.5px] text-ink-mute">{{ t('The invitation to Sky-immo is sent to this address. Someone who already has an account keeps it.') }}</span>
        </label>
        <label class="block">
          <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Phone (optional)') }}</span>
          <input v-model="person.phone" type="tel" maxlength="30" autocomplete="off" inputmode="tel" :disabled="busy" class="field" />
        </label>
      </div>

      <!-- the tenant above, the lease below -->
      <h4 class="eyebrow border-t border-line pt-5">{{ t('Lease information') }}</h4>
      <LeaseFields :terms="terms" :frequencies="form.frequencies" :currency="form.currency" :min-start="form.startDate" :disabled="busy" />
    </form>
    <template #actions>
      <Btn :disabled="busy" :label="t('Cancel')" @click="emit('update:open', false)" />
      <Btn variant="brand" icon="lucide-user-plus" :loading="busy" :disabled="!form || !ready" :label="t('Create the lease')" @click="submit" />
    </template>
  </Sheet>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { toast } from 'frappe-ui'
import Sheet from './Sheet.vue'
import Btn from './Btn.vue'
import Chips from './Chips.vue'
import LeaseFields from './LeaseFields.vue'
import ErrorState from './ErrorState.vue'
import Skeleton from './Skeleton.vue'
import { get, post } from '@/api'
import { t } from '@/i18n'

const props = defineProps({ open: Boolean, property: { type: String, required: true } })
const emit = defineEmits(['update:open', 'created'])

const form = ref(null)
const error = ref(null)
const busy = ref(false)
const mode = ref('new')
const customer = ref('')
const person = reactive({ name: '', email: '', phone: '' })
const terms = reactive({ startDate: '', endDate: '', frequency: 'Monthly', rent: 0, deposit: 0, noticePeriod: null })

/** Twelve months, the day before the anniversary: PropMS counts the end date in the lease. */
function yearAfter(start) {
  const d = new Date(`${start}T00:00:00`)
  d.setFullYear(d.getFullYear() + 1)
  d.setDate(d.getDate() - 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

async function load() {
  error.value = null
  form.value = null
  try {
    const f = await get('get_new_lease_form', { property: props.property })
    Object.assign(terms, { startDate: f.startDate, endDate: yearAfter(f.startDate), frequency: f.frequency, rent: f.rent, deposit: f.deposit, noticePeriod: null })
    Object.assign(person, { name: '', email: '', phone: '' })
    customer.value = ''
    mode.value = 'new'
    form.value = f
  } catch (e) {
    error.value = e
  }
}
watch(() => props.open, (open) => open && load(), { immediate: true })

const ready = computed(() => {
  const who = mode.value === 'existing' ? !!customer.value : person.name.trim() && person.email.trim()
  return !!(who && terms.startDate && terms.endDate && terms.rent > 0 && terms.noticePeriod !== null && terms.noticePeriod !== '')
})

async function submit() {
  if (busy.value || !ready.value) return
  busy.value = true
  try {
    const result = await post('register_tenant', {
      property: props.property,
      start_date: terms.startDate,
      end_date: terms.endDate,
      frequency: terms.frequency,
      rent: terms.rent,
      deposit: terms.deposit || 0,
      notice_period: terms.noticePeriod,
      ...(mode.value === 'existing' ? { customer: customer.value } : { tenant_name: person.name.trim(), email: person.email.trim(), phone: person.phone.trim() }),
    })
    toast.success(result.invited ? t('Lease created. The invitation is on its way.') : t('Lease created.'))
    emit('update:open', false)
    emit('created', result)
  } catch (e) {
    toast.error(e.message)
  } finally {
    busy.value = false
  }
}
</script>
