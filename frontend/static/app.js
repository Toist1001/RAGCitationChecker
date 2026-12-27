const icons = {
  book: 'M12 6c-4-3-7-2-10-2v15c4-1 7 0 10 2 3-2 6-3 10-2V4c-3 0-6-1-10 2v15',
  external: 'M14 3h7v7m0-7L10 14M9 5H4v15h15v-5',
  down: 'M6 9l6 6 6-6', right: 'M9 6l6 6-6 6', x:'M6 6l12 12M18 6 6 18',
  code:'M7 6l-6 6 6 6m10-12 6 6-6 6M14 3l-4 18',
  file:'M14 2H5v20h14V7l-5-5v6h5M8 12h8m-8 4h6',
  report:'M8 5H5v17h15V5h-4M9 2h6v5H9zM8 12h8m-8 5h5',
  align:'M4 5h16M8 10h12M8 15h12M4 20h16M2 10l2 2-2 2',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  check:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M7 12l3 3 7-7',
  clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v5m0-9v.5',
  play:'M6 4v16l14-8z', download:'M12 2v13m-5-5 5 5 5-5M4 15v6h16v-6',
  filter:'M2 4h20l-8 9v6l-4 2v-8z',
  link:'M10 13a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2',
  bulb:'M9 18c0-4-4-4-4-9a7 7 0 0 1 14 0c0 5-4 5-4 9zm1 4h4',
  half:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 2v20',
  cross:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M8 8l8 8m0-8-8 8',
  alert:'M12 3 1 21h22zM12 10v4m0 3v.1',
  copy:'M9 9h12v12H9zM5 15H3V3h12v2',
  list:'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1'
}
function save(name, data) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:'application/json'}))
  a.download = name + '.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

const app = Vue.createApp({
  data: () => ({
    raw:'', samples:[], sampleName:'加载示例', report:null, external:false, mode:'正在连接',
    opened:'', filter:'', busy:false, dirty:false, error:'', jsonView:false,
    selected:null, reviews:{}, draft:{}, copyText:'复制',
    labels:{supported:'已支持', partially_supported:'部分支持', unsupported:'无依据', contradicted:'矛盾'},
    symbols:{supported:'check', partially_supported:'half', unsupported:'alert', contradicted:'cross'}
  }),
  async mounted() {
    try {
      const state = await (await fetch('/health')).json()
      this.external = state.external_llm
      this.mode = this.external ? 'LLM 辅助模式' : '本地模式'
      this.samples = await (await fetch('/api/examples')).json()
      this.loadSample(0)
      if (!this.external) await this.run()
    } catch {
      this.error = '无法加载示例，请检查后端服务。'
    }
  },
  computed: {
    syntaxOk() {
      try { JSON.parse(this.raw); return true } catch { return false }
    },
    lines() {
      // Vue 使用文本插值，粘贴内容不作为 HTML 执行
      return this.raw.split('\n').map(line => {
        const parts = line.split(/("(?:\\.|[^"\\])*"\s*:?)/g)
        return parts.map(text => ({text, style:text.endsWith(':')?'key':text.startsWith('"')?'str':''}))
      })
    },
    filtered() {
      return this.report.results.filter(r => !this.filter || this.filter === r.verdict)
    },
    metrics() {
      const s = this.report.summary
      return [
        {name:'断言总数', value:s.total, icon:'list', tone:'blue'},
        {name:'引用覆盖率', value:this.percent(s.citation_coverage), icon:'link', tone:'green'},
        {name:'无依据', value:s.unsupported, icon:'alert', tone:'amber'},
        {name:'矛盾', value:s.contradicted, icon:'cross', tone:'red'}
      ]
    }
  },
  methods: {
    percent: n => Math.round(n*100)+'%',
    best: r => r.evidence.find(e => e.id===r.best_evidence_id) || r.evidence[0],
    wrong: r => r.verdict === 'supported' && r.claim.citations.length > r.valid_citations.length,
    changed() {
      this.error = ''
      this.sampleName = '加载示例'
      this.dirty = true
      this.sync()
    },
    clearInput() { this.raw=''; this.changed(); this.$refs.editor.focus() },
    loadSample(i) {
      this.raw = JSON.stringify(this.samples[i].input,null,2)
      this.changed()
      this.sampleName = this.samples[i].name
      this.$refs.editor.scrollTop = 0
    },
    sync() {
      this.$nextTick(() => {
        this.$refs.highlight.scrollTop = this.$refs.editor.scrollTop
      })
    },
    format() {
      try {
        this.raw = JSON.stringify(JSON.parse(this.raw),null,2)
        this.error = ''
        this.sync()
      } catch { this.error = '无法格式化，请检查 JSON 的引号、逗号与括号。' }
    },
    async run() {
      if (this.busy) return
      if (!this.syntaxOk) { this.error='请粘贴有效的 JSON。'; return }
      this.busy=true
      this.error=''
      const submitted = this.raw
      try {
        const response = await fetch('/api/check', {
          method:'POST', headers:{'Content-Type':'application/json'}, body:submitted
        })
        const data = await response.json()
        if (!response.ok) {
          this.error = Array.isArray(data.detail) ? data.detail.map(e=>e.loc.slice(1).join('.')+' '+e.msg).join('，') : data.detail
          return
        }
        this.report = data
        this.opened = data.results[0].claim.id
        this.reviews = {}
        this.selected = null
        this.filter = ''
        this.jsonView = false
        this.dirty = this.raw !== submitted
      } catch { this.error='质检请求失败，请检查服务是否可用。' }
      finally { this.busy=false }
    },
    review(row) {
      this.selected = row
      this.draft = {...(this.reviews[row.claim.id] || {verdict:row.verdict, note:''})}
      this.$refs.dialog.showModal()
    },
    saveReview() {
      this.reviews[this.selected.claim.id] = {...this.draft}
      this.$refs.dialog.close()
    },
    exportReviews() { save('reviews-'+this.report.report_id, {report_id:this.report.report_id,reviews:this.reviews}) },
    download() { save('report-'+this.report.report_id,this.report) },
    async copy() {
      try {
        await navigator.clipboard.writeText(JSON.stringify(this.report,null,2))
        this.copyText='已复制'
      } catch { this.copyText='请手动复制' }
      setTimeout(()=>{this.copyText='复制'},1800)
    }
  }
})
app.component('icon', {
  props:{name:String,size:{default:17}},
  setup: props => () => Vue.h('svg', {
    width:props.size, height:props.size, viewBox:'0 0 24 24', fill:props.name==='play'?'currentColor':'none',
    stroke:'currentColor', 'stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':'true'
  },[Vue.h('path',{d:icons[props.name]})])
})
app.mount('#app')
