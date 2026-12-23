<template>
  <div>
    <PageHeader :eyebrow="data?.buildingName" :title="data?.name || t('Property')" :back="'/proprietaire/biens'" :back-label="t('My properties')">
      <template v-if="data" #meta><div class="mt-3"><StatusBadge kind="property" :status="data.status" /></div></template>
    </PageHeader>

    <ErrorState v-if="error" :error="error" @retry="reload" />
    <Skeleton v-else-if="!data" :rows="3" tall />
    <SectionNav v-if="data && !error" :items="jumps" :label="t('Sections of this page')" />
    <div v-if="data && !error" class="grid grid-cols-[minmax(0,1fr)] gap-4 md:grid-cols-[minmax(0,1fr)_320px] md:items-start md:gap-5 lg:grid-cols-[minmax(0,1fr)_360px] lg:gap-6">
      <aside class="space-y-4 md:order-2 md:sticky md:top-20">
        <PropertyFacts :features="data.features" :building-name="data.buildingName" />
        <LeaseTerms v-if="data.currentLease" id="lease" :lease="data.currentLease" :title="t('Current lease')">
          <div class="mt-4 rounded-app bg-paper-deep/70 p-4">
            <p class="eyebrow mb-2">{{ t('Tenant') }}</p>
            <div class="flex items-center gap-3">
              <Initials :name="data.currentLease.tenant.name" />
              <div class="min-w-0">
                <p class="truncate text-[15px] font-semibold text-ink">{{ data.currentLease.tenant.name }}</p>
                <p class="text-[12.5px] text-ink-mute">{{ t('Moved in on {0}', date(data.currentLease.startDate)) }}</p>
              </div>
            </div>
          </div>
          <Btn class="mt-4" variant="primary" block icon="lucide-user-round" :label="t('See the tenant and their payments')" :to="leaseHref(data.currentLease.id)" />
        </LeaseTerms>
        <Panel v-else id="lease" :title="t('Current lease')" padded>
          <p class="text-[14px] text-ink-mute">{{ t('This property is vacant. No lease is running.') }}</p>
          <Btn v-if="data.canAddTenant" class="mt-4" variant="brand" block icon="lucide-user-plus" :label="t('Add a tenant')" @click="adding = true" />
        </Panel>
        <Btn v-if="data.currentLease?.actions?.canEdit" variant="secondary" block icon="lucide-pencil" :label="t('Manage the lease')" :to="leaseHref(data.currentLease.id)" />
      </aside>

      <div class="min-w-0 space-y-8 md:order-1">
        <section v-if="data.currentLease" id="schedule">
          <h2 class="mb-3 font-display text-[22px] text-ink">{{ t('Rent schedule') }}</h2>
          <ScheduleList :lines="data.currentLease.schedule" base="/proprietaire" />
        </section>

        <section id="invoices">
          <div class="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 class="font-display text-[22px] text-ink">{{ t('Invoices') }}</h2>
            <Chips v-model="tab" :label="t('Invoices')" :options="[{ value: 'due', label: t('To collect'), count: due.length }, { value: 'paid', label: t('Paid'), count: paid.length }]" />
          </div>
          <InvoiceList v-if="rows.length" :key="tab" :invoices="rows" base="/proprietaire" show-tenant />
          <p v-else class="surface px-5 py-6 text-center text-[14px] text-ink-mute">{{ tab === 'due' ? t('Nothing to collect on this property.') : t('No paid invoice yet.') }}</p>
        </section>

        <section id="repairs">
          <h2 class="mb-3 font-display text-[22px] text-ink">{{ t('Repairs') }}</h2>
          <IssueList v-if="data.issues.length" :issues="data.issues" base="/proprietaire" show-tenant />
          <p v-else class="surface px-5 py-6 text-center text-[14px] text-ink-mute">{{ t('No repair request on this property.') }}</p>
        </section>

        <section id="past">
          <h2 class="mb-3 font-display text-[22px] text-ink">{{ t('Past leases') }}</h2>
          <p v-if="!data.pastLeases.length" class="surface px-5 py-6 text-center text-[14px] text-ink-mute">{{ t('No past lease for this property.') }}</p>
          <ul v-else class="stagger surface divide-y divide-line overflow-hidden">
            <Row v-for="l in data.pastLeases" :key="l.id" :to="leaseHref(l.id)">
              <p class="truncate text-[14.5px] font-semibold text-ink">{{ l.tenant.name }}</p>
              <p class="text-[12.5px] text-ink-mute">{{ l.endDate ? t('{0} to {1}', date(l.startDate), date(l.endDate)) : date(l.startDate) }}</p>
              <template #end><StatusBadge kind="lease" :status="l.status" /></template>
            </Row>
          </ul>
        </section>
      </div>
    </div>
    <NewLeaseSheet v-if="data?.canAddTenant" v-model:open="adding" :property="data.id" @created="created" />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PageHeader from '@/components/PageHeader.vue'
import Panel from '@/components/Panel.vue'
import IssueList from '@/components/IssueList.vue'
import PropertyFacts from '@/components/PropertyFacts.vue'
import Row from '@/components/Row.vue'
import SectionNav from '@/components/SectionNav.vue'
import Btn from '@/components/Btn.vue'
import Chips from '@/components/Chips.vue'
import Initials from '@/components/Initials.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import LeaseTerms from '@/components/LeaseTerms.vue'
import ScheduleList from '@/components/ScheduleList.vue'
import InvoiceList from '@/components/InvoiceList.vue'
import ErrorState from '@/components/ErrorState.vue'
import Skeleton from '@/components/Skeleton.vue'
import NewLeaseSheet from '@/components/NewLeaseSheet.vue'
import { useLoad } from '@/load'
import { t } from '@/i18n'
import { date } from '@/format'

const props = defineProps({ id: String })
const { data, error, reload } = useLoad('get_property', () => ({ name: props.id }))
const leaseHref = (id) => `/proprietaire/baux/${encodeURIComponent(id)}`
const route = useRoute()
const router = useRouter()
// "Add a tenant" from the list of properties opens the form here (?add=1). The query is dropped at
// once, so it cannot race the move to the new lease once the form is sent.
const adding = ref(false)
watch(
  () => data.value?.canAddTenant,
  (can) => {
    if (!route.query.add) return
    if (can) adding.value = true
    router.replace({ query: { ...route.query, add: undefined } })
  },
)
function created(result) {
  router.push(leaseHref(result.lease))
}
const tab = ref('due')
const due = computed(() => (data.value?.invoices || []).filter((i) => i.outstanding > 0))
const paid = computed(() => (data.value?.invoices || []).filter((i) => i.outstanding <= 0))
const rows = computed(() => (tab.value === 'due' ? due.value : paid.value))
// phone: jump straight to a section instead of scrolling past the others
const jumps = computed(() => [
  { id: 'lease', label: t('Lease'), icon: 'lucide-file-text' },
  ...(data.value?.currentLease ? [{ id: 'schedule', label: t('Rent schedule'), icon: 'lucide-calendar-days' }] : []),
  { id: 'invoices', label: t('Invoices'), icon: 'lucide-receipt-text', count: due.value.length },
  { id: 'repairs', label: t('Repairs'), icon: 'lucide-wrench', count: data.value?.issues.length },
  { id: 'past', label: t('Past leases'), icon: 'lucide-history', count: data.value?.pastLeases.length },
])
</script>
