<template>
  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px">
      <div>
        <h2 style="margin:0;font-size:20px">算法题库</h2>
        <div style="font-size:13px;color:var(--muted)">
          预置 5 道经典题，第 5 题（Count Primes）可用于演示 TLE 触发与 AI Debug Agent 闭环优化
        </div>
      </div>
      <button class="btn" @click="load">刷新</button>
    </div>

    <div v-if="errorMsg" class="alert-error">{{ errorMsg }}</div>
    <div v-else-if="loading" style="color:var(--muted);padding:20px 0">加载题目列表中...</div>
    <table v-else style="width:100%;border-collapse:collapse;font-size:14px">
      <thead>
        <tr style="border-bottom:2px solid var(--border);text-align:left;color:var(--muted)">
          <th style="padding:10px 8px">ID</th>
          <th style="padding:10px 8px">题目名称</th>
          <th style="padding:10px 8px">难度</th>
          <th style="padding:10px 8px">时间限制</th>
          <th style="padding:10px 8px">内存限制</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="p in problems" :key="p.id" style="border-bottom:1px solid var(--border)">
          <td style="padding:12px 8px">#{{ p.id }}</td>
          <td style="padding:12px 8px;font-weight:600">
            <router-link :to="`/problems/${p.id}`">{{ p.title }}</router-link>
          </td>
          <td style="padding:12px 8px">
            <span :class="['badge', `badge-${(p.difficulty || 'Easy').toLowerCase()}`]">
              {{ p.difficulty }}
            </span>
          </td>
          <td style="padding:12px 8px">{{ p.time_limit_ms }} ms</td>
          <td style="padding:12px 8px">{{ p.memory_limit_mb }} MB</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { fetchProblems } from '../api/client'

const problems = ref([])
const loading = ref(true)
const errorMsg = ref('')

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    problems.value = await fetchProblems()
  } catch (err) {
    errorMsg.value = err.message || '加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>
