import { panelChange } from './utils/panelChange'
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import AppIcon from './components/AppIcon.vue'
import App from './App.vue'
import router from './router'
// Three global stylesheets only:
//   tokens.css  design tokens and light/dark mappings
//   goodui.css  offline type faces, material/density atoms
//   theme.css   skeleton layout, base atoms, shared component overrides
// Page-specific presentation lives in each view/component as <style scoped>.
import './styles/tokens.css'
import './styles/goodui.css'
import './styles/theme.css'
import { initInterface } from './stores/interface'

initInterface()
const app = createApp(App)
app.directive('panel-change', panelChange)
app.component('AppIcon', AppIcon)
app.use(createPinia())
app.use(router)
app.mount('#app')
router.isReady().then(() => window.nsh?.postMessage?.('workspace-ready'))
