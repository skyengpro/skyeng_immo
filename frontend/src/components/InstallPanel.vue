<template>
  <Panel v-if="canInstall" :title="t('Install the app')" padded class="md:col-span-2">
    <div class="flex items-start gap-4">
      <Logo mark-only mark-class="size-11" class="shrink-0" />
      <div class="min-w-0 flex-1">
        <p class="text-[13.5px] text-ink-soft">{{ t('Install Sky-immo on your phone, tablet or computer.') }}</p>
        <Btn class="mt-3" variant="brand" icon="lucide-download" :label="t('Install')" @click="startInstall" />
      </div>
    </div>
  </Panel>
</template>

<script setup>
import Panel from './Panel.vue'
import Logo from './Logo.vue'
import Btn from './Btn.vue'
import { canInstall, startInstall } from '@/install'
import { t } from '@/i18n'
</script>
