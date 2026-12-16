<template>
  <div class="modal-mask" @click.self="$emit('close')">
    <div class="card modal-box">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
        <div style="display:flex;gap:8px">
          <button :class="['btn', mode === 'login' && 'btn-primary']" @click="mode = 'login'">登录</button>
          <button :class="['btn', mode === 'register' && 'btn-primary']" @click="mode = 'register'">注册</button>
        </div>
        <button class="btn" @click="$emit('close')">关闭</button>
      </div>

      <div v-if="mode === 'login'" style="display:flex;gap:8px;margin-bottom:12px;flex-wrap:wrap">
        <button type="button" class="btn" style="font-size:12px" @click="fillAccount('student1', 'Student@2026')">
          一键填入 student1
        </button>
        <button type="button" class="btn" style="font-size:12px" @click="fillAccount('admin', 'Admin@2026')">
          一键填入 admin
        </button>
      </div>

      <form @submit.prevent="submit" style="display:flex;flex-direction:column;gap:10px">
        <label style="font-size:13px">
          用户名
          <input v-model="username" required minlength="3" maxlength="64" class="input" placeholder="3~64位用户名" />
        </label>
        <label style="font-size:13px">
          密码
          <input v-model="password" type="password" required minlength="6" maxlength="72" class="input" placeholder="6~72位密码" />
        </label>
        <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
        <div v-if="infoMsg" class="alert-warn">{{ infoMsg }}</div>
        <button type="submit" class="btn btn-primary" :disabled="loading">
          {{ loading ? '提交中...' : mode === 'login' ? '登录' : '注册并登录' }}
        </button>
      </form>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { login, register } from '../api/client'

const emit = defineEmits(['close', 'success'])

const mode = ref('login')
const username = ref('')
const password = ref('')
const loading = ref(false)
const errorMsg = ref('')
const infoMsg = ref('')

function fillAccount(u, p) {
  username.value = u
  password.value = p
  errorMsg.value = ''
}

async function submit() {
  errorMsg.value = ''
  infoMsg.value = ''
  loading.value = true
  try {
    if (mode.value === 'register') {
      await register(username.value.trim(), password.value)
      infoMsg.value = '注册成功，正在自动登录...'
    }
    const user = await login(username.value.trim(), password.value)
    emit('success', user)
  } catch (err) {
    errorMsg.value = err.message || '操作失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
}
.modal-box {
  width: 380px;
  max-width: 92vw;
}
.input {
  width: 100%;
  margin-top: 4px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 14px;
}
</style>
