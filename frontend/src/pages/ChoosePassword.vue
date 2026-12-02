<template>
  <div class="flex min-h-[100dvh] flex-col bg-paper lg:grid lg:min-h-screen lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
    <section class="relative shrink-0 overflow-hidden bg-[#0F3357] text-white lg:min-h-screen">
      <div class="absolute inset-0 bg-[radial-gradient(120%_80%_at_0%_0%,#1d5d96_0%,transparent_60%),radial-gradient(90%_70%_at_100%_100%,#0a2540_0%,transparent_70%)]" />
      <Skyline class="pointer-events-none absolute inset-x-0 bottom-0 hidden h-[34%] w-full text-white/[.07] lg:block" />
      <div class="relative flex h-full flex-col justify-between gap-3 px-6 py-4 sm:gap-10 sm:px-10 sm:py-7 lg:px-14 lg:py-12">
        <Logo inverted mark-class="size-9 rounded-app ring-1 ring-white/20 sm:size-11 sm:rounded-app" />
        <div class="max-w-[420px]">
          <p class="eyebrow mb-4 hidden !text-[#a9d4f7] sm:block">{{ t('Welcome to Sky-immo') }}</p>
          <h1 class="max-w-[360px] font-display text-[24px] leading-[1.1] sm:max-w-none sm:text-[44px] lg:max-w-[380px] lg:text-[52px]">
            {{ t('Your properties,') }} <em class="italic text-[#a9d4f7]">{{ t('clear as the sky.') }}</em>
          </h1>
        </div>
        <p class="hidden text-[12.5px] text-white/50 lg:block">© {{ new Date().getFullYear() }} Sky-immo · {{ t('Rental management made simple') }}</p>
      </div>
    </section>

    <section class="relative flex min-h-0 flex-1 flex-col lg:min-h-screen">
      <div class="flex justify-end p-5 max-lg:absolute max-lg:right-0 max-lg:top-0 max-lg:p-3 sm:p-7">
        <div class="flex items-center rounded-full border border-line bg-card p-0.5" role="group" :aria-label="t('Language')">
          <button v-for="language in ['fr', 'en']" :key="language" class="rounded-full px-3 py-1 text-[11.5px] font-semibold uppercase tracking-wide transition"
            :class="lang === language ? 'bg-ink text-on-ink' : 'text-ink-mute hover:text-ink'" :aria-pressed="lang === language" @click="setLanguage(language)">{{ language }}</button>
        </div>
      </div>
      <div class="flex flex-1 items-center justify-center px-6 py-8 sm:pb-16 sm:pt-0">
        <div class="rise w-full max-w-[380px]">
          <template v-if="key">
            <h2 class="font-display text-[34px] leading-none text-ink sm:text-[44px]">{{ t('Choose your password') }}</h2>
            <p class="mt-2 text-[14px] text-ink-mute sm:mt-3 sm:text-[15px]">{{ t('Your account is ready. Choose a password to sign in to Sky-immo.') }}</p>
            <form class="mt-7 space-y-5" @submit.prevent="submit">
              <label class="block">
                <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Password') }}</span>
                <input v-model="password" :type="show ? 'text' : 'password'" autocomplete="new-password" required class="field" />
              </label>
              <label class="block">
                <span class="mb-1.5 block text-[13px] font-semibold text-ink">{{ t('Confirm password') }}</span>
                <input v-model="confirmation" :type="show ? 'text' : 'password'" autocomplete="new-password" required class="field" />
              </label>
              <label class="flex cursor-pointer items-center gap-2 text-[13px] text-ink-soft">
                <input v-model="show" type="checkbox" class="size-4 rounded border-line text-sky-mid focus:ring-sky-mid" />
                {{ t('Show password') }}
              </label>
              <p v-if="error" role="alert" class="rounded-app bg-alert-soft px-3.5 py-2.5 text-[13px] text-alert">{{ error }}</p>
              <Btn type="submit" variant="primary" size="lg" block :loading="loading" :label="t('Choose my password')" />
            </form>
          </template>
          <template v-else>
            <h2 class="font-display text-[34px] leading-none text-ink sm:text-[44px]">{{ t('This link is invalid') }}</h2>
            <p class="mt-3 text-[14px] text-ink-mute sm:text-[15px]">{{ t('Ask your property manager for a new invitation.') }}</p>
            <RouterLink to="/connexion" class="mt-7 inline-flex font-medium text-ink-soft underline decoration-line-strong underline-offset-4 hover:text-ink">{{ t('Back to sign in') }}</RouterLink>
          </template>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import Logo from '@/components/Logo.vue'
import Btn from '@/components/Btn.vue'
import Skyline from '@/components/Skyline.vue'
import { post } from '@/api'
import { lang, setLanguage, t } from '@/i18n'

const key = new URLSearchParams(window.location.search).get('key') || ''
const password = ref('')
const confirmation = ref('')
const show = ref(false)
const error = ref('')
const loading = ref(false)

async function submit() {
  error.value = ''
  if (password.value !== confirmation.value) {
    error.value = t('Passwords do not match.')
    return
  }
  loading.value = true
  try {
    const redirect = await post('frappe.core.doctype.user.user.update_password', { new_password: password.value, key })
    window.location.replace(typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : '/sky-immo/')
  } catch (e) {
    error.value = e.message || t('This link is invalid or has expired. Ask your property manager for a new invitation.')
    loading.value = false
  }
}
</script>
