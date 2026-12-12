import { useEffect, useRef, useState } from 'react'
import { Badge, Button, Checkbox, Divider, Drawer, Empty, InputNumber, Popconfirm, Progress, Space, Tag, Tooltip, Typography, message } from 'antd'
import {
  CloudDownloadOutlined, PauseCircleOutlined, PlayCircleOutlined,
  DeleteOutlined, SettingOutlined,
} from '@ant-design/icons'
import { downloadApi, DlTask, DlSettings } from '../api'

const { Text } = Typography

const STATUS_META: Record<DlTask['status'], { label: string; color: string }> = {
  running: { label: '下载中', color: 'processing' },
  queued: { label: '排队中', color: 'default' },
  paused: { label: '已暂停', color: 'warning' },
  done: { label: '已完成', color: 'success' },
}

export function TaskItem({ t, onAction }: { t: DlTask; onAction: () => void }) {
  const [busy, setBusy] = useState(false)
  const meta = STATUS_META[t.status]
  const percent = t.total ? Math.round((t.done / t.total) * 100) : 0
  const failN = t.failed.length
  const skipN = t.skipped || 0
  const skipDetail = t.skip_details || []
  const skipExists = skipDetail.filter(s => s.reason === 'exists').length
  const skipCharging = skipDetail.filter(s => s.reason === 'not_charging').length

  // ⭐跳过 ≠ 失败. 进度条只有真失败才变红, 全部处理完(含跳过)是绿色完成态.
  const barStatus = t.status === 'running' ? 'active'
    : failN > 0 && t.status === 'done' ? 'exception' : undefined

  const skipTip = (
    <div style={{ fontSize: 12 }}>
      已跳过 {skipN} 个(不算失败)
      {skipExists > 0 && <div>· 目录里已有同一个视频: {skipExists}</div>}
      {skipCharging > 0 && <div>· 不是充电专属视频: {skipCharging}</div>}
    </div>
  )
  const failTip = (
    <div style={{ fontSize: 12, maxWidth: 420 }}>
      {t.failed.slice(0, 5).map(f => (
        <div key={f.aid} style={{ wordBreak: 'break-all', marginBottom: 2 }}>{f.aid}: {f.error}</div>
      ))}
      {failN > 5 && <div>…共 {failN} 个</div>}
      <div style={{ marginTop: 4 }}>再点一次「下载」只会补失败的, 已下载的会自动跳过</div>
    </div>
  )

  const act = async (fn: () => Promise<{ ok: boolean; error?: string }>) => {
    setBusy(true)
    try {
      const r = await fn()
      if (!r.ok) message.warning(r.error || '操作失败')
    } finally {
      setBusy(false)
      onAction()
    }
  }

  return (
    <div className="glass-card" style={{ padding: '12px 16px', marginBottom: 12 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
        {/* 全部处理完但有真失败 -> 别再说"已完成", 用"部分失败" */ }
        <Tag color={t.status === 'done' && failN > 0 ? 'error' : meta.color} style={{ marginInlineEnd: 0 }}>
          {t.status === 'done' && failN > 0 ? '部分失败' : meta.label}
        </Tag>
        <Text strong ellipsis style={{ flex: 1 }} title={t.title}>{t.title || t.path}</Text>
        <Space size={4}>
          {t.status === 'running' && (
            <Tooltip title="暂停">
              <Button size="small" type="text" loading={busy} icon={<PauseCircleOutlined />}
                onClick={() => act(() => downloadApi.pause(t.task_id))} />
            </Tooltip>
          )}
          {t.status === 'paused' && (
            <Tooltip title="继续下载">
              <Button size="small" type="text" loading={busy} icon={<PlayCircleOutlined style={{ color: '#52c41a' }} />}
                onClick={() => act(() => downloadApi.resume(t.task_id))} />
            </Tooltip>
          )}
          {t.status === 'queued' && (
            <Tooltip title="移出队列(暂停)">
              <Button size="small" type="text" loading={busy} icon={<PauseCircleOutlined />}
                onClick={() => act(() => downloadApi.pause(t.task_id))} />
            </Tooltip>
          )}
          <Popconfirm title="删除该任务记录?" description="已下载的视频文件不会被删除" onConfirm={() => act(() => downloadApi.remove(t.task_id))}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      </div>
      <Progress percent={percent} size="small"
        status={barStatus}
        format={() => `${t.done}/${t.total}`} />
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 2 }}>
        <Text type="secondary" style={{ fontSize: 12 }} ellipsis title={t.path}>{t.path}</Text>
        <Space size={8} style={{ flexShrink: 0, marginLeft: 8 }}>
          {t.only_charging && <Tag color="gold" style={{ marginInlineEnd: 0 }}>仅充电</Tag>}
          {skipN > 0 && (
            <Tooltip title={skipTip}>
              <Text style={{ fontSize: 12, color: '#52c41a', fontWeight: 500, cursor: 'help' }}>
                已跳过 {skipN}
              </Text>
            </Tooltip>
          )}
          {failN > 0 && (
            <Tooltip title={failTip}>
              <Text type="danger" style={{ fontSize: 12, cursor: 'help' }}>失败 {failN}</Text>
            </Tooltip>
          )}
        </Space>
      </div>
    </div>
  )
}

export default function TaskDrawer() {
  const [open, setOpen] = useState(false)
  const [tasks, setTasks] = useState<DlTask[]>([])
  const [settings, setSettings] = useState<DlSettings>({ max_parallel: 2, auto_resume: false })
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null)

  const activeN = tasks.filter(t => t.status === 'running' || t.status === 'queued').length

  const refresh = async () => {
    try {
      const [t, s] = await Promise.all([downloadApi.tasks(), downloadApi.settings()])
      if (t.ok) setTasks(t.data)
      if (s.ok) setSettings(s.data)
    } catch { /* 后端没起时静默 */ }
  }

  useEffect(() => { refresh() }, [])

  // 打开面板时3s轮询; 关闭时降到15s(只为header角标)
  useEffect(() => {
    if (pollRef.current) clearInterval(pollRef.current)
    pollRef.current = setInterval(refresh, open ? 3000 : 15000)
    return () => { if (pollRef.current) clearInterval(pollRef.current) }
  }, [open])

  const saveSettings = async (patch: Partial<DlSettings>) => {
    const next = { ...settings, ...patch }
    setSettings(next)
    const r = await downloadApi.putSettings(patch)
    if (!r.ok) message.warning(r.error || '设置保存失败')
    refresh()
  }

  return (
    <>
      <Badge count={activeN} size="small" offset={[-4, 6]}>
        <Button icon={<CloudDownloadOutlined />} onClick={() => setOpen(true)}>任务</Button>
      </Badge>
      <Drawer title="下载任务" width={420} open={open} onClose={() => setOpen(false)}>
        <div className="glass-card" style={{ padding: '12px 16px', marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
            <SettingOutlined />
            <Text strong>队列设置</Text>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
            <Text>并行任务数</Text>
            <InputNumber min={1} max={5} value={settings.max_parallel}
              onChange={v => v && saveSettings({ max_parallel: v })} />
          </div>
          <Checkbox checked={settings.auto_resume}
            onChange={e => saveSettings({ auto_resume: e.target.checked })}>
            启动后自动续接未完成的任务
          </Checkbox>
        </div>
        <Divider style={{ margin: '8px 0 16px' }} />
        {tasks.length === 0 ? (
          <Empty description="暂无下载任务" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        ) : (
          tasks.map(t => <TaskItem key={t.task_id} t={t} onAction={refresh} />)
        )}
      </Drawer>
    </>
  )
}
