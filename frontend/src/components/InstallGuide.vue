<template>
  <!-- Safari has no install prompt for sites: these steps lead to its own Share menu -->
  <Sheet :open="install.guideOpen" :title="t('Install the app')" :message="t('Safari installs it from its Share menu, in three steps.')" @update:open="install.guideOpen = $event">
    <ol class="space-y-3">
      <li v-for="(step, i) in steps" :key="i" class="flex items-start gap-3 rounded-app border border-line bg-paper px-3.5 py-3">
        <span class="flex size-9 shrink-0 items-center justify-center rounded-full bg-card text-sky-mid shadow-card">
          <span :class="step.icon" class="size-[18px]" />
        </span>
        <div class="min-w-0 flex-1">
          <p class="text-[13.5px] font-semibold text-ink">{{ i + 1 }}. {{ t(step.title) }}</p>
          <p v-if="step.hint" class="mt-0.5 text-[12.5px] leading-snug text-ink-mute">{{ t(step.hint) }}</p>
        </div>
      </li>
    </ol>
    <template #actions>
      <Btn variant="brand" :label="t('Got it')" @click="install.guideOpen = false" />
    </template>
  </Sheet>
</template>

<script setup>
import { computed } from 'vue'
import Sheet from './Sheet.vue'
import Btn from './Btn.vue'
import { install } from '@/install'
import { t } from '@/i18n'

const PHONE = [
  {
    icon: 'lucide-share',
    title: 'Tap the Share button.',
    hint: 'At the bottom of the screen on iPhone, at the top on iPad. If you do not see it, tap the ••• button first.',
  },
  { icon: 'lucide-square-plus', title: 'Choose Add to Home Screen.', hint: 'Scroll down the list if you do not see it.' },
  { icon: 'lucide-check', title: 'Tap Add.', hint: 'Sky-immo then opens from its icon on your home screen, like an app.' },
]
const MAC = [
  { icon: 'lucide-share', title: 'Click the Share button.', hint: 'In the Safari toolbar, at the top right. Add to Dock is also in the File menu.' },
  { icon: 'lucide-app-window', title: 'Choose Add to Dock.' },
  { icon: 'lucide-check', title: 'Click Add.', hint: 'Sky-immo then opens from the Dock and Launchpad, like an app.' },
]
const steps = computed(() => (install.ios ? PHONE : MAC))
</script>
