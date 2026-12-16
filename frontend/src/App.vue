<template>
  <div>
    <header class="topbar">
      <router-link to="/" class="brand">
        <span>OJ Microservices</span>
        <span class="badge" style="background:#e0e7ff;color:#3730a3">Go + Python + AI Agent</span>
      </router-link>

      <div style="display:flex;align-items:center;gap:12px">
        <template v-if="currentUser">
          <span style="font-size:14px;color:#475569">
            {{ currentUser.username }} ({{ currentUser.role }})
          </span>
          <button class="btn" @click="handleLogout">退出</button>
        </template>
        <button v-else class="btn btn-primary" @click="showAuth = true">登录 / 注册</button>
      </div>
    </header>

    <main class="container">
      <router-view :current-user="currentUser" @require-login="showAuth = true" />
    </main>

    <AuthModal v-if="showAuth" @close="showAuth = false" @success="onAuthSuccess" />
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import AuthModal from './components/AuthModal.vue'
import { clearSession, fetchMe, getSavedUser } from './api/client'

const currentUser = ref(getSavedUser())
const showAuth = ref(false)

onMounted(async () => {
  if (localStorage.getItem('oj_token')) {
    try {
      currentUser.value = await fetchMe()
    } catch {
      clearSession()
      currentUser.value = null
    }
  }
})

function onAuthSuccess(user) {
  currentUser.value = user
  showAuth.value = false
}

function handleLogout() {
  clearSession()
  currentUser.value = null
}
</script>
