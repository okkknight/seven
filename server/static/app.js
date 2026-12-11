const h = React.createElement;

const jobStatus = {
  queued: '排队中',
  awaiting_local_confirmation: '等待设备确认',
  running: '执行中',
  ok: '已完成',
  denied: '设备已拒绝',
  error: '执行失败',
  cancelled: '已取消',
  timed_out: '已超时',
  disconnected: '设备已断线'
};

const jobAction = {
  code: '运行代码',
  hostname: '设备名称',
  system: '系统信息',
  time: '系统时间',
  disk: '磁盘使用情况'
};

const jobTone = {
  queued: 'neutral',
  awaiting_local_confirmation: 'warning',
  running: 'active',
  ok: 'success',
  denied: 'danger',
  error: 'danger',
  cancelled: 'neutral',
  timed_out: 'danger',
  disconnected: 'neutral'
};

const platformName = value => ({darwin: 'macOS', linux: 'Linux', windows: 'Windows'}[value] || value);

function deviceMode(device) {
  if (device.code_mode === 'workspace') return {label: '当前工作区', tone: 'success'};
  if (device.code_mode === 'full_review') {
    return {
      label: device.code_auto_approve ? '完全访问 · 自动执行' : '完全访问 · 需确认',
      tone: 'warning'
    };
  }
  return {label: '仅诊断', tone: 'neutral'};
}

function shortId(value) {
  return value ? value.slice(0, 8) : '';
}

function Brand() {
  return h('div', {className: 'brand'},
    h('span', {className: 'brand-mark', 'aria-hidden': 'true'}, '7'),
    h('span', null, h('strong', null, 'Seven'), h('small', null, 'Personal agent'))
  );
}

function StatusDot({online}) {
  return h('span', {className: 'status-dot ' + (online ? 'is-online' : 'is-offline'), 'aria-hidden': 'true'});
}

class App extends React.Component {
  constructor(props) {
    super(props);
    this.state = {
      signedIn: false,
      loginAvailable: false,
      loadingSession: true,
      loginPending: false,
      devices: [],
      jobs: [],
      device: '',
      chatInput: '',
      chatHistory: [],
      chatSession: null,
      chatPending: false,
      chatError: '',
      runnerBuilds: null,
      runnerDevice: {},
      selectedRunner: '',
      runnerError: '',
      loadingRunner: false,
      downloadingRunner: false,
      status: '连接中',
      error: '',
      view: 'chat',
      runnerOpen: false,
      inspectorOpen: false
    };
  }

  componentDidMount() {
    const oldKey = location.pathname === '/' ? 'agent-token' : 'agent-token:' + location.pathname;
    sessionStorage.removeItem(oldKey);
    this.refreshSession();
  }

  componentWillUnmount() {
    clearTimeout(this.retryConnection);
    if (this.ws) {
      this.ws.onclose = null;
      this.ws.close();
    }
  }

  async refreshSession() {
    try {
      const response = await this.request('./api/session');
      const session = await response.json();
      this.setState({
        signedIn: session.signed_in,
        loginAvailable: session.login_available,
        loadingSession: false
      });
      if (session.signed_in) {
        this.connect();
        if (this.state.runnerBuilds === null) this.loadRunnerBuilds();
      }
    } catch (error) {
      this.setState({loadingSession: false, error: error.message});
    }
  }

  async request(path, opts = {}) {
    const response = await fetch(path, {
      ...opts,
      headers: {'Content-Type': 'application/json', ...opts.headers}
    });
    if (!response.ok) {
      let message = '请求失败（' + response.status + '）';
      try {
        const body = await response.json();
        message = body.detail || message;
      } catch (_) {}
      throw Error(message);
    }
    return response;
  }

  connect() {
    const endpoint = new URL('./ws', document.querySelector('base')?.href || location.href);
    endpoint.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const socket = new WebSocket(endpoint);
    this.ws = socket;
    socket.onmessage = event => {
      const snapshot = JSON.parse(event.data);
      this.setState(state => ({
        ...snapshot,
        device: snapshot.devices.some(device => device.id === state.device && device.online)
          ? state.device : '',
        status: '已连接'
      }));
    };
    socket.onclose = () => {
      this.setState({status: '重新连接中'});
      this.retryConnection = setTimeout(() => this.refreshSession(), 2000);
    };
  }

  async login(event) {
    event.preventDefault();
    if (this.state.loginPending) return;
    const form = event.currentTarget;
    const fields = new FormData(form);
    this.setState({loginPending: true, error: ''});
    try {
      await this.request('./auth/login', {
        method: 'POST',
        body: JSON.stringify({username: fields.get('username'), password: fields.get('password')})
      });
      form.reset();
      await this.refreshSession();
    } catch (error) {
      form.elements.password.value = '';
      this.setState({error: error.message});
    } finally {
      this.setState({loginPending: false});
    }
  }

  async logout() {
    try {
      await this.request('./auth/logout', {method: 'POST'});
      location.reload();
    } catch (error) {
      this.setState({error: error.message});
    }
  }

  async loadRunnerBuilds() {
    if (this.state.loadingRunner) return;
    this.setState({loadingRunner: true, runnerError: ''});
    try {
      const [device, response] = await Promise.all([
        detectRunnerDevice(navigator),
        this.request('./api/runner-builds', {cache: 'no-store'})
      ]);
      const builds = await response.json();
      const recommended = recommendRunnerBuild(device, builds);
      this.setState({
        runnerBuilds: builds,
        runnerDevice: device,
        selectedRunner: recommended ? runnerBuildKey(recommended) : ''
      });
    } catch (error) {
      this.setState({runnerError: error.message});
    } finally {
      this.setState({loadingRunner: false});
    }
  }

  async download() {
    const {selectedRunner, downloadingRunner} = this.state;
    if (!selectedRunner || downloadingRunner) return;
    this.setState({downloadingRunner: true, runnerError: ''});
    try {
      const response = await this.request('./api/download/' + selectedRunner);
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a');
      link.href = url;
      const build = this.state.runnerBuilds.find(item => runnerBuildKey(item) === selectedRunner);
      link.download = 'runner-' + selectedRunner.replace('/', '-') + '.' + (build?.format || 'zip');
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      this.setState({runnerError: error.message});
    } finally {
      this.setState({downloadingRunner: false});
    }
  }

  onlineDevices() {
    return this.state.devices.filter(device => device.online);
  }

  activeDevice() {
    const online = this.onlineDevices();
    return online.find(device => device.id === this.state.device) || (online.length === 1 ? online[0] : null);
  }

  targetId() {
    return this.activeDevice()?.id || '';
  }

  selectDevice(deviceId) {
    this.setState({device: deviceId, error: ''});
  }

  navigate(view) {
    this.setState({view, inspectorOpen: false, error: ''});
  }

  async sendChat(event) {
    event.preventDefault();
    const message = this.state.chatInput.trim();
    if (!message || this.state.chatPending || this.state.status !== '已连接') return;
    this.setState({chatPending: true, chatError: '', error: ''});
    try {
      const response = await this.request('./api/chat', {
        method: 'POST',
        body: JSON.stringify({message, session_id: this.state.chatSession})
      });
      const {session_id, reply} = await response.json();
      this.setState(state => ({
        chatSession: session_id,
        chatInput: '',
        chatHistory: [...state.chatHistory, {message, reply}]
      }));
      if (this.composerInput) this.composerInput.style.height = '';
    } catch (error) {
      this.setState({chatError: error.message});
    } finally {
      this.setState({chatPending: false});
    }
  }

  handleComposerKeyDown(event) {
    if (event.key === 'Enter' && !event.shiftKey) this.sendChat(event);
  }

  resizeComposer(event) {
    const input = event.currentTarget;
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 168) + 'px';
  }

  async runQuickDiagnostic(action) {
    const deviceId = this.targetId();
    if (!deviceId) {
      this.setState({error: '请先选择一台在线设备。'});
      return;
    }
    this.setState({error: ''});
    try {
      await this.request('./api/task', {
        method: 'POST',
        body: JSON.stringify({device_id: deviceId, message: action})
      });
      if (this.state.view !== 'activity') this.setState({view: 'activity'});
    } catch (error) {
      this.setState({error: error.message});
    }
  }

  async cancelJob(id) {
    try {
      await this.request('./api/jobs/' + encodeURIComponent(id) + '/cancel', {method: 'POST'});
    } catch (error) {
      this.setState({error: error.message});
    }
  }

  renderStatus() {
    const connected = this.state.status === '已连接';
    return h('span', {className: 'connection-pill ' + (connected ? 'is-connected' : 'is-connecting'), role: 'status'},
      h('span', {className: 'status-dot ' + (connected ? 'is-online' : 'is-pending'), 'aria-hidden': 'true'}),
      this.state.status
    );
  }

  renderTargetSelector(className = '') {
    const online = this.onlineDevices();
    const active = this.activeDevice();
    if (!online.length) {
      return h('span', {className: 'target-chip is-empty ' + className}, '没有在线设备');
    }
    if (online.length === 1) {
      return h('span', {className: 'target-chip ' + className},
        h(StatusDot, {online: true}), active.name,
        h('span', {className: 'target-meta'}, deviceMode(active).label)
      );
    }
    return h('label', {className: 'target-select ' + className},
      h('span', null, '目标设备'),
      h('select', {
        'aria-label': '目标设备',
        value: this.state.device,
        onChange: event => this.selectDevice(event.target.value)
      },
        h('option', {value: ''}, '选择设备'),
        ...online.map(device => h('option', {key: device.id, value: device.id}, device.name))
      )
    );
  }

  renderSidebar() {
    const {view, status} = this.state;
    const onlineCount = this.onlineDevices().length;
    const activeCount = this.state.jobs.filter(job => ['queued', 'awaiting_local_confirmation', 'running'].includes(job.status)).length;
    const nav = [
      ['chat', '对话', null],
      ['devices', '设备', onlineCount || null],
      ['activity', '活动', activeCount || null]
    ];
    return h('aside', {className: 'sidebar'},
      h(Brand),
      h('button', {className: 'new-chat-button', type: 'button', onClick: () => {
        this.setState({view: 'chat', chatHistory: [], chatSession: null, chatInput: '', chatError: ''});
      }}, h('span', {'aria-hidden': 'true'}, '+'), '新建对话'),
      h('nav', {className: 'side-nav', 'aria-label': '主导航'}, ...nav.map(([key, label, count]) =>
        h('button', {key, type: 'button', className: key === view ? 'is-active' : '',
          'aria-current': key === view ? 'page' : undefined, onClick: () => this.navigate(key)},
          h('span', null, label),
          count ? h('span', {className: 'nav-count'}, count) : null
        )
      )),
      h('button', {className: 'sidebar-cta', type: 'button', onClick: () => this.setState({runnerOpen: true})},
        '添加 Runner', h('span', {'aria-hidden': 'true'}, '↗')),
      h('div', {className: 'sidebar-footer'},
        h('div', {className: 'sidebar-status'},
          h('span', {className: 'status-dot ' + (status === '已连接' ? 'is-online' : 'is-pending')}),
          h('span', null, status)
        ),
        this.state.loginAvailable && h('button', {type: 'button', onClick: () => this.logout()}, '退出登录')
      )
    );
  }

  renderTopbar() {
    const titles = {
      chat: ['对话', '把任务交给你的设备'],
      devices: ['设备', '管理已连接的设备'],
      activity: ['活动', '查看任务进度和执行结果']
    };
    const [title, subtitle] = titles[this.state.view];
    return h('header', {className: 'topbar'},
      h('div', {className: 'topbar-title'},
        h('h1', null, title),
        h('p', null, subtitle)
      ),
      h('div', {className: 'topbar-actions'},
        this.renderStatus(),
        h('button', {className: 'context-button', type: 'button', onClick: () => this.setState({inspectorOpen: true})}, '设备上下文'),
        h('button', {className: 'primary-button compact', type: 'button', onClick: () => this.setState({runnerOpen: true})}, '添加设备')
      )
    );
  }

  renderEmptyChat() {
    const prompts = [
      ['查看我的设备', '列出当前在线的设备，告诉我它们的系统和执行模式。'],
      ['检查 Mac', '查看 Mac 的系统版本和磁盘使用情况。'],
      ['在工作区写代码', '在 ~/.seven 里创建一个脚本，运行测试并总结结果。']
    ];
    return h('div', {className: 'chat-empty'},
      h('div', {className: 'empty-orbit', 'aria-hidden': 'true'}, h('span', null, '7')),
      h('h2', null, '今天想让 Seven 做什么？'),
      h('p', null, '描述任务即可。Seven 会选择合适的设备，执行后把结果带回这段对话。'),
      h('div', {className: 'prompt-grid'}, ...prompts.map(([title, prompt]) =>
        h('button', {key: title, className: 'prompt-card', type: 'button',
          onClick: () => this.setState({chatInput: prompt})},
          h('strong', null, title), h('span', null, prompt)
        )
      ))
    );
  }

  renderChatMessages() {
    const {chatHistory, chatPending} = this.state;
    return h('div', {className: 'chat-messages', role: 'log', 'aria-label': '对话记录'},
      ...chatHistory.map(({message, reply}, index) => h('div', {className: 'turn', key: index},
        h('div', {className: 'message user-message'},
          h('div', {className: 'message-author'}, '你'),
          h('div', {className: 'message-body'}, message)
        ),
        h('div', {className: 'message agent-message'},
          h('div', {className: 'agent-avatar', 'aria-hidden': 'true'}, '7'),
          h('div', {className: 'agent-content'},
            h('div', {className: 'message-author'}, 'Seven'),
            h('div', {className: 'message-body'}, reply)
          )
        )
      )),
      chatPending && h('div', {className: 'message agent-message pending-message', role: 'status'},
        h('div', {className: 'agent-avatar', 'aria-hidden': 'true'}, '7'),
        h('div', {className: 'agent-content'},
          h('div', {className: 'message-author'}, 'Seven'),
          h('div', {className: 'typing-dots', 'aria-label': '正在处理'}, h('span'), h('span'), h('span'))
        )
      )
    );
  }

  renderChatView() {
    const {chatInput, chatPending, status} = this.state;
    return h('div', {className: 'chat-page'},
      h('div', {className: 'chat-scroll'},
        this.state.chatHistory.length ? this.renderChatMessages() : this.renderEmptyChat(),
        this.state.chatError && h('div', {className: 'inline-error', role: 'alert'},
          h('span', null, this.state.chatError),
          h('button', {type: 'button', onClick: () => this.setState({chatError: ''})}, '关闭')
        )
      ),
      h('form', {className: 'composer', onSubmit: event => this.sendChat(event)},
        h('div', {className: 'composer-topline'},
          h('div', {className: 'composer-context'}, h('span', {className: 'eyebrow'}, '发送到'), this.renderTargetSelector('composer-target')),
          h('span', {className: 'composer-hint'}, 'Enter 发送 · Shift + Enter 换行')
        ),
        h('div', {className: 'composer-box'},
          h('textarea', {
            ref: input => { this.composerInput = input; },
            'aria-label': '对话消息',
            placeholder: '描述你想让 Seven 完成的任务…',
            value: chatInput,
            maxLength: 4000,
            rows: 1,
            disabled: chatPending || status !== '已连接',
            onChange: event => this.setState({chatInput: event.target.value}),
            onInput: event => this.resizeComposer(event),
            onKeyDown: event => this.handleComposerKeyDown(event)
          }),
          h('button', {className: 'send-button', type: 'submit',
            disabled: status !== '已连接' || chatPending || !chatInput.trim()},
            chatPending ? '处理中' : '发送'
          )
        ),
        h('div', {className: 'composer-footnote'},
          h('span', null, '设备操作使用 Runner 当前权限'),
          h('span', null, status === '已连接' ? '连接正常' : '等待连接')
        )
      )
    );
  }

  renderDeviceCard(device, compact = false) {
    const active = device.id === this.targetId();
    const mode = deviceMode(device);
    return h('article', {key: device.id, className: 'device-card ' + (active ? 'is-selected' : '') + (device.online ? '' : ' is-offline')},
      h('div', {className: 'device-card-head'},
        h('div', {className: 'device-symbol', 'aria-hidden': 'true'}, device.os === 'darwin' ? 'M' : device.os === 'linux' ? 'L' : 'W'),
        h('div', {className: 'device-identity'},
          h('strong', null, device.name),
          h('span', null, platformName(device.os) + ' · ' + device.arch)
        ),
        h('span', {className: 'device-state ' + (device.online ? 'is-online' : 'is-offline')},
          h(StatusDot, {online: device.online}), device.online ? '在线' : '离线'
        )
      ),
      h('div', {className: 'device-card-meta'},
        h('span', {className: 'mode-pill ' + mode.tone}, mode.label),
        device.code_mode && h('span', {className: 'workspace-pill'}, '~/.seven')
      ),
      device.online && h('div', {className: 'device-card-actions'},
        !active && h('button', {className: 'secondary-button compact', type: 'button', onClick: () => this.selectDevice(device.id)}, '设为目标'),
        active && h('span', {className: 'selected-label'}, '当前目标'),
        !compact && h('button', {className: 'ghost-button compact', type: 'button', onClick: () => this.setState({device: device.id, view: 'chat'})}, '打开对话')
      )
    );
  }

  renderDevicesView() {
    const {devices} = this.state;
    const online = devices.filter(device => device.online).length;
    return h('div', {className: 'page-scroll'},
      h('section', {className: 'page-intro'},
        h('div', null,
          h('span', {className: 'eyebrow'}, '设备网络'),
          h('h2', null, online + ' 台设备在线'),
          h('p', null, '选择目标后，Seven 会在对应设备上执行任务。')
        ),
        h('button', {className: 'primary-button', type: 'button', onClick: () => this.setState({runnerOpen: true})}, '连接新设备')
      ),
      devices.length
        ? h('div', {className: 'device-grid'}, ...devices.map(device => this.renderDeviceCard(device)))
        : h('div', {className: 'large-empty'},
          h('span', {className: 'empty-number'}, '01'),
          h('h2', null, '还没有连接设备'),
          h('p', null, '下载 Runner 并在这台设备上启动，Seven 会自动发现它。'),
          h('button', {className: 'primary-button', type: 'button', onClick: () => this.setState({runnerOpen: true})}, '下载 Runner')
        )
    );
  }

  renderJobCard(job, compact = false) {
    const device = this.state.devices.find(item => item.id === job.device_id);
    const cancellable = device && device.transport === 'websocket' && ['queued', 'awaiting_local_confirmation', 'running'].includes(job.status);
    return h('article', {key: job.id, className: 'job-card ' + (compact ? 'is-compact' : '')},
      h('div', {className: 'job-card-head'},
        h('span', {className: 'job-indicator tone-' + (jobTone[job.status] || 'neutral'), 'aria-hidden': 'true'}),
        h('div', {className: 'job-title'},
          h('strong', null, jobAction[job.action] || job.action),
          h('span', null, device?.name || job.device_id)
        ),
        h('span', {className: 'job-status tone-' + (jobTone[job.status] || 'neutral')}, jobStatus[job.status] || job.status)
      ),
      job.status === 'denied' && h('p', {className: 'job-note'}, 'Runner 拒绝了本次操作，没有执行脚本。'),
      job.status === 'error' && h('p', {className: 'job-note'}, '任务执行失败，请展开输出查看原因。'),
      job.output && h('details', {className: 'job-output'},
        h('summary', null, '查看输出'),
        h('pre', null, job.output)
      ),
      h('div', {className: 'job-foot'},
        h('code', null, shortId(job.id)),
        cancellable && h('button', {className: 'text-button danger', type: 'button', onClick: () => this.cancelJob(job.id)}, '取消任务')
      )
    );
  }

  renderActivityView() {
    const jobs = this.state.jobs.slice().reverse();
    const active = jobs.filter(job => ['queued', 'awaiting_local_confirmation', 'running'].includes(job.status));
    const completed = jobs.filter(job => !active.includes(job));
    return h('div', {className: 'page-scroll'},
      h('section', {className: 'page-intro'},
        h('div', null,
          h('span', {className: 'eyebrow'}, '执行记录'),
          h('h2', null, active.length ? active.length + ' 个任务正在进行' : '当前没有运行中的任务'),
          h('p', null, '这里保留最近的任务状态和 Runner 返回的输出。')
        )
      ),
      !jobs.length ? h('div', {className: 'large-empty'},
        h('span', {className: 'empty-number'}, '02'),
        h('h2', null, '还没有任务记录'),
        h('p', null, '从对话或设备快捷操作发送任务后，进度会出现在这里。')
      ) : h('div', {className: 'activity-columns'},
        h('section', {className: 'activity-section'},
          h('div', {className: 'section-heading'}, h('h3', null, '进行中'), h('span', null, active.length)),
          active.length ? active.map(job => this.renderJobCard(job)) : h('p', {className: 'muted-copy'}, '没有进行中的任务。')
        ),
        h('section', {className: 'activity-section'},
          h('div', {className: 'section-heading'}, h('h3', null, '最近完成'), h('span', null, completed.length)),
          completed.length ? completed.slice(0, 20).map(job => this.renderJobCard(job)) : h('p', {className: 'muted-copy'}, '完成的任务会显示在这里。')
        )
      )
    );
  }

  renderInspector() {
    const active = this.activeDevice();
    const online = this.onlineDevices();
    const activeJobs = this.state.jobs.filter(job => ['queued', 'awaiting_local_confirmation', 'running'].includes(job.status)).slice().reverse();
    return h('div', {className: 'inspector-layer'},
      this.state.inspectorOpen && h('button', {className: 'inspector-scrim', type: 'button', 'aria-label': '关闭设备上下文', onClick: () => this.setState({inspectorOpen: false})}),
      h('aside', {className: 'inspector ' + (this.state.inspectorOpen ? 'is-open' : ''), 'aria-label': '设备上下文'},
        h('div', {className: 'inspector-head'},
          h('div', null, h('span', {className: 'eyebrow'}, '当前上下文'), h('h2', null, '设备')),
          h('button', {className: 'icon-button inspector-close', type: 'button', 'aria-label': '关闭设备上下文', onClick: () => this.setState({inspectorOpen: false})}, '×')
        ),
        active ? h('div', {className: 'active-device'},
          h('div', {className: 'active-device-head'},
            h('span', {className: 'device-symbol large', 'aria-hidden': 'true'}, active.os === 'darwin' ? 'M' : active.os === 'linux' ? 'L' : 'W'),
            h('div', null, h('h3', null, active.name), h('p', null, platformName(active.os) + ' · ' + active.arch))
          ),
          h('div', {className: 'active-device-specs'},
            h('div', null, h('span', null, '状态'), h('strong', null, h(StatusDot, {online: true}), '在线')),
            h('div', null, h('span', null, '模式'), h('strong', null, deviceMode(active).label)),
            h('div', null, h('span', null, '工作目录'), h('strong', {className: 'mono'}, active.code_mode ? '~/.seven' : '诊断模式'))
          ),
          h('div', {className: 'quick-actions'},
            h('span', {className: 'eyebrow'}, '快捷操作'),
            h('div', {className: 'quick-grid'},
              ...['system', 'disk', 'time', 'hostname'].map(action =>
                h('button', {key: action, type: 'button', className: 'quick-action', onClick: () => this.runQuickDiagnostic(action)},
                  jobAction[action]
                )
              )
            )
          )
        ) : online.length > 1 ? h('div', {className: 'inspector-empty'},
          h('span', {className: 'empty-number'}, 'TARGET'),
          h('h3', null, '选择目标设备'),
          h('p', null, '当前有多台设备在线。先选择一台，再开始任务。'),
          h('div', {className: 'quick-grid'}, ...online.map(device =>
            h('button', {key: device.id, className: 'quick-action', type: 'button', onClick: () => this.selectDevice(device.id)}, device.name)
          ))
        ) : h('div', {className: 'inspector-empty'},
          h('span', {className: 'empty-number'}, '00'),
          h('h3', null, '尚无在线设备'),
          h('p', null, '启动 Runner 后，设备会自动出现在这里。'),
          h('button', {className: 'primary-button full', type: 'button', onClick: () => this.setState({runnerOpen: true})}, '添加设备')
        ),
        h('div', {className: 'inspector-activity'},
          h('div', {className: 'section-heading'}, h('h3', null, '正在执行'), h('span', null, activeJobs.length)),
          activeJobs.length ? activeJobs.slice(0, 4).map(job => this.renderJobCard(job, true))
            : h('p', {className: 'muted-copy'}, '当前没有运行中的任务。')
        )
      )
    );
  }

  renderRunnerDrawer() {
    const {runnerBuilds, runnerDevice, selectedRunner, runnerError, loadingRunner, downloadingRunner} = this.state;
    const recommended = recommendRunnerBuild(runnerDevice, runnerBuilds || []);
    const selected = runnerBuilds?.find(build => runnerBuildKey(build) === selectedRunner);
    const detectedOS = runnerPlatformNames[runnerDevice.platform];
    const isMac = runnerDevice.platform === 'darwin';
    const deviceLabel = detectedOS && (runnerDevice.version ? detectedOS + ' ' + runnerDevice.version : detectedOS);
    const macBuilds = (runnerBuilds || []).filter(build => build.platform === 'darwin');
    const macTooOld = isMac && macBuilds.length && macBuilds.every(build => !runnerMeetsMinimum(runnerDevice, build));
    let guidance = (detectedOS ? '检测到 ' + detectedOS + '，请选择目标设备的系统。' : '请选择目标设备的系统和芯片。');
    if (runnerDevice.unsupported) guidance = '当前设备不支持运行 Runner。你也可以为另一台电脑下载。';
    else if (macTooOld) guidance = '当前 ' + deviceLabel + ' 低于 Runner 的系统要求。';
    else if (recommended) guidance = '已为 ' + deviceLabel + ' 推荐兼容版本。';
    else if (isMac && !runnerDevice.arch) guidance = '浏览器没有提供 Mac 芯片类型，请选择 Apple 芯片或 Intel 芯片。';
    else if (detectedOS && runnerDevice.arch) guidance = '服务器暂未提供适合当前设备的 Runner。';

    return h('div', {className: 'drawer-backdrop', onMouseDown: event => {
      if (event.target === event.currentTarget) this.setState({runnerOpen: false});
    }},
      h('section', {className: 'runner-drawer', role: 'dialog', 'aria-modal': 'true', 'aria-labelledby': 'runner-title'},
        h('div', {className: 'drawer-head'},
          h('div', null, h('span', {className: 'eyebrow'}, '连接设备'), h('h2', {id: 'runner-title'}, '添加 Runner')),
          h('button', {className: 'icon-button', type: 'button', 'aria-label': '关闭', onClick: () => this.setState({runnerOpen: false})}, '×')
        ),
        h('div', {className: 'setup-steps'},
          h('div', null, h('span', null, '1'), h('p', null, '下载适合目标设备的 Runner。')),
          h('div', null, h('span', null, '2'), h('p', null, '在设备上启动，自动完成注册。')),
          h('div', null, h('span', null, '3'), h('p', null, '设备上线后即可在对话中选择。'))
        ),
        !runnerBuilds ? h('div', {className: 'drawer-loading'},
          loadingRunner ? h('p', {className: 'muted-copy', role: 'status'}, '正在查找可下载的版本…')
            : h('button', {className: 'secondary-button', type: 'button', onClick: () => this.loadRunnerBuilds()}, '重新加载')
        ) : runnerBuilds.length ? h('div', {className: 'download-panel'},
          h('p', {className: 'download-guidance'}, guidance),
          h('label', {className: 'field-label'}, 'Runner 版本',
            h('select', {value: selectedRunner, disabled: downloadingRunner,
              onChange: event => this.setState({selectedRunner: event.target.value, runnerError: ''})},
              h('option', {value: ''}, '选择要下载的版本'),
              ...runnerBuilds.map(build => h('option', {key: runnerBuildKey(build), value: runnerBuildKey(build)}, runnerBuildLabel(build)))
            )
          ),
          h('button', {className: 'primary-button full', type: 'button', disabled: !selected || downloadingRunner, onClick: () => this.download()},
            downloadingRunner ? '正在准备下载…' : '下载 Runner'),
          selected?.format === 'dmg' ? h('div', {className: 'install-note'},
            h('strong', null, 'macOS 安装'),
            h('p', null, '打开 DMG，把 Seven Runner 拖进「应用程序」，然后双击启动。')
          ) : h('div', {className: 'install-note'},
            h('strong', null, '命令行启动'),
            h('code', null, selected?.platform === 'windows' ? '.\\runner.exe' : 'chmod +x runner && ./runner')
          )
        ) : h('p', {className: 'muted-copy'}, '服务器暂未提供 Runner 下载。'),
        runnerError && h('div', {className: 'inline-error', role: 'alert'},
          h('span', null, runnerError),
          h('button', {type: 'button', onClick: () => this.setState({runnerError: ''})}, '关闭')
        )
      )
    );
  }

  renderErrorBanner() {
    if (!this.state.error) return null;
    return h('div', {className: 'global-error', role: 'alert'},
      h('span', null, this.state.error),
      h('button', {type: 'button', onClick: () => this.setState({error: ''})}, '关闭')
    );
  }

  renderSignedIn() {
    const view = this.state.view;
    return h('div', {className: 'app-shell'},
      this.renderSidebar(),
      h('main', {className: 'workspace'},
        this.renderTopbar(),
        this.renderErrorBanner(),
        h('div', {className: 'workspace-content'},
          view === 'chat' && this.renderChatView(),
          view === 'devices' && this.renderDevicesView(),
          view === 'activity' && this.renderActivityView()
        )
      ),
      this.renderInspector(),
      this.state.runnerOpen && this.renderRunnerDrawer()
    );
  }

  renderLogin() {
    const s = this.state;
    return h('main', {className: 'auth-screen'},
      h('section', {className: 'auth-story'},
        h(Brand),
        h('div', {className: 'auth-copy'},
          h('span', {className: 'eyebrow'}, 'Cloud agent · Local execution'),
          h('h1', null, '一个 Agent，'),
          h('h1', null, '连接你的所有设备。'),
          h('p', null, 'Seven 在云端思考，在你选择的设备上执行，并把结果带回同一个对话。')
        ),
        h('div', {className: 'auth-signal'},
          h('span', {className: 'signal-line'}),
          h('span', null, '对话 · 设备 · 执行 · 回传')
        )
      ),
      h('section', {className: 'auth-panel'},
        h('div', {className: 'auth-card'},
          h('span', {className: 'eyebrow'}, '欢迎回来'),
          h('h2', null, '登录 Seven'),
          h('p', null, '使用站点管理员提供的账号继续。'),
          s.loadingSession ? h('p', {className: 'muted-copy'}, '正在检查登录状态…')
            : s.loginAvailable ? h('form', {onSubmit: event => this.login(event)},
              h('label', {className: 'field-label'}, '用户名',
                h('input', {name: 'username', placeholder: '输入用户名', autoComplete: 'username', maxLength: 128, required: true})
              ),
              h('label', {className: 'field-label'}, '密码',
                h('input', {name: 'password', placeholder: '输入密码', type: 'password', autoComplete: 'current-password', maxLength: 512, required: true})
              ),
              h('button', {className: 'primary-button full', type: 'submit', disabled: s.loginPending}, s.loginPending ? '正在登录…' : '登录'),
              s.error && h('p', {className: 'form-error', role: 'alert'}, s.error)
            ) : h('p', {className: 'muted-copy'}, '网页登录尚未配置。')
        )
      )
    );
  }

  render() {
    return this.state.signedIn ? this.renderSignedIn() : this.renderLogin();
  }
}

ReactDOM.render(h(App), document.getElementById('root'));
