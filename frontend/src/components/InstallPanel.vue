<template>
  <Panel v-if="canInstall" :title="t('Install the app')" padded class="md:col-span-2">
    <div class="flex items-start gap-4">
      <Logo mark-only mark-class="size-11" class="shrink-0" />
      <div class="min-w-0 flex-1">
        <p class="text-[13.5px] text-ink-soft">{{ t('Install Sky-immo on your phone, tablet or computer.') }}</p>
        <Btn v-if="install.offer" class="mt-3" variant="brand" icon="lucide-download" :label="t('Install')" @click="installApp" />
        <p v-else class="mt-3 flex items-start gap-2 text-[12.5px] text-ink-mute">
          <span class="lucide-info mt-0.5 size-4 shrink-0 text-sky-mid" />
          {{ t(howTo) }}
        </p>
      </div>
    </div>
  </Panel>
</template>

<script setup>
import { computed } from 'vue'
import Panel from './Panel.vue'
import Logo from './Logo.vue'
import Btn from './Btn.vue'
import { install, canInstall, installApp } from '@/install'
import { t } from '@/i18n'

// No offer from the browser: say where its own install command is.
const howTo = computed(() =>
  install.ios
    ? 'Add Sky-immo to your home screen: Share, then Add to Home Screen.'
    : install.macSafari
      ? 'In Safari, open the File menu, then Add to Dock.'
      : 'If your browser offers it, open its menu, then Install app or Add to Home Screen.',
)
</script>
