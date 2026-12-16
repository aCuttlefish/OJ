import { createRouter, createWebHistory } from 'vue-router'
import ProblemListView from './views/ProblemListView.vue'
import ProblemDetailView from './views/ProblemDetailView.vue'

const routes = [
  { path: '/', name: 'problems', component: ProblemListView },
  { path: '/problems/:id', name: 'problem-detail', component: ProblemDetailView },
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
