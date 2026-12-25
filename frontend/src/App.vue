<template>
  <div>
    <header class="topbar">
      <div style="display:flex;align-items:center">
        <router-link to="/" class="brand">
          <span>BIT OJ</span>
        </router-link>
        <nav class="nav-links">
          <router-link to="/" class="nav-link" exact-active-class="router-link-active">题库</router-link>
          <router-link to="/lists" class="nav-link">
            待做题单
            <span v-if="todoCount > 0" class="nav-badge">{{ todoCount }}</span>
          </router-link>
          <router-link to="/submissions" class="nav-link">提交记录</router-link>
        </nav>
      </div>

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
import { computed, onMounted, ref, watch } from 'vue'
import AuthModal from './components/AuthModal.vue'
import { clearSession, fetchMe, getSavedUser } from './api/client'
import { getDefaultTodoCount, setTodoStoreUser } from './utils/todoStore'

const currentUser = ref(getSavedUser())
const showAuth = ref(false)
const todoCount = computed(() => getDefaultTodoCount())

watch(
  () => currentUser.value?.username,
  (username) => setTodoStoreUser(username),
  { immediate: true }
)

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
