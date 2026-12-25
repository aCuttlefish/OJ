import { createRouter, createWebHistory } from 'vue-router'
import ProblemListView from './views/ProblemListView.vue'
import ProblemDetailView from './views/ProblemDetailView.vue'
import ProblemListsView from './views/ProblemListsView.vue'
import SubmissionsView from './views/SubmissionsView.vue'

const routes = [
  { path: '/', name: 'problems', component: ProblemListView },
  { path: '/problems/:id', name: 'problem-detail', component: ProblemDetailView },
  { path: '/lists', name: 'problem-lists', component: ProblemListsView },
  { path: '/submissions', name: 'submissions', component: SubmissionsView },
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
