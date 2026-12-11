// ChessFinder 的 AI 找比赛助手（共用组件见 ai.js）
(function () {
  window.AI_APP = {
    app: 'chessfinder', title: '找比赛助手', bottom: 84,
    placeholder: 'Which ones are good for a 1200 kid this month?',
    chips: [
      { label: '这个月适合孩子的', q: '在当前列表里，挑出这个月最适合 1000–1500 分孩子参加的 3–5 个比赛，说明理由。' },
      { label: '离我最近的周末赛', q: '列表里离我最近的周末比赛有哪些？' },
      { label: '性价比最高', q: '按报名费和比赛轮次，哪几个比赛性价比最高？' }
    ],
    context: function () {
      try { var l = CF.list(); return '今天 ' + new Date().toISOString().slice(0, 10) + '\n我的位置：' + (CF.where() || '未知') + '\n当前筛选后的比赛（最多 40 个）：\n' + (l.join('\n') || '（没有）'); } catch (e) { return ''; }
    }
  };
})();
