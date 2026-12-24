import { useEffect, useState } from 'react'
import { Alert, Button, Card, InputNumber, Skeleton, Tag, message } from 'antd'
import type { AuthUser } from './authApi'
import { fetchCasePolicy, updateCasePolicy, type CasePolicy } from './caseApi'
import AppIcon from './icons'
import './policy.css'

type Props = { user: AuthUser }

export default function PolicyPage({ user }: Props) {
  const [policy, setPolicy] = useState<CasePolicy | null>(null)
  const [operatorSla, setOperatorSla] = useState(12)
  const [managerSla, setManagerSla] = useState(24)
  const [listingSla, setListingSla] = useState(24)
  const [marginPercent, setMarginPercent] = useState(30)
  const [maxRisk, setMaxRisk] = useState(3)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const canManage = user.permissions.includes('config:manage')

  const adopt = (value: CasePolicy) => {
    setPolicy(value)
    setOperatorSla(value.operator_sla_hours)
    setManagerSla(value.manager_sla_hours)
    setListingSla(value.listing_sla_hours)
    setMarginPercent(Math.round(value.min_gross_margin * 1000) / 10)
    setMaxRisk(value.max_risk_total)
  }

  useEffect(() => {
    fetchCasePolicy().then(payload => adopt(payload.policy)).catch(err => message.error((err as Error).message)).finally(() => setLoading(false))
  }, [])

  const save = async () => {
    if (!canManage || saving) return
    setSaving(true)
    try {
      const payload = await updateCasePolicy({ operator_sla_hours: operatorSla, manager_sla_hours: managerSla, listing_sla_hours: listingSla, min_gross_margin: marginPercent / 100, max_risk_total: maxRisk })
      adopt(payload.policy)
      message.success('策略已保存，新的 SLA 与风险准入立即应用于 Case')
    } catch (err) { message.error((err as Error).message) }
    finally { setSaving(false) }
  }

  return <div className="wb-policy-page">
    <div className="policy-intro">
      <div>
        <span className="case-eyebrow">BUSINESS RULES</span>
        <p><b>可复用业务规则</b>：组织内所有 Case 使用同一套 SLA 和选品风险基线；策略例外不会绕过人工审批。</p>
      </div>
      <Tag color={canManage ? 'blue' : 'default'}>{canManage ? '管理员可编辑' : '只读'}</Tag>
    </div>

    <Alert className="policy-note" type="info" showIcon message="规则只影响 Case 的 SLA、风险检查和特批说明要求，不会自动审批、发布或修改历史决定。历史决定保留当时的意见与审计。" />

    {loading || !policy ? <Card className="ops-panel" size="small"><Skeleton active paragraph={{ rows: 8 }} /></Card> : <>
      <div className="policy-grid">
        <Card className="ops-panel policy-card" size="small" title={<span className="policy-card-title"><AppIcon name="bell" size={16} />岗位 SLA</span>}>
          <p className="wb-note">从 Case 进入当前阶段的时间开始计时；超过 SLA 后案件标记“超时”，催办自动升级为 urgent。</p>
          <div className="policy-field"><label htmlFor="policy-operator-sla"><b>运营确认</b><small>待运营确认选品结论</small></label><InputNumber id="policy-operator-sla" aria-label="运营确认 SLA（小时）" value={operatorSla} onChange={value => setOperatorSla(Number(value ?? 1))} min={1} max={168} addonAfter="小时" disabled={!canManage} /></div>
          <div className="policy-field"><label htmlFor="policy-manager-sla"><b>主决策审批</b><small>选品、上新方案、复盘审批</small></label><InputNumber id="policy-manager-sla" aria-label="主决策审批 SLA（小时）" value={managerSla} onChange={value => setManagerSla(Number(value ?? 1))} min={1} max={168} addonAfter="小时" disabled={!canManage} /></div>
          <div className="policy-field"><label htmlFor="policy-listing-sla"><b>上新准备</b><small>接手、生成方案、提交发布</small></label><InputNumber id="policy-listing-sla" aria-label="上新准备 SLA（小时）" value={listingSla} onChange={value => setListingSla(Number(value ?? 1))} min={1} max={168} addonAfter="小时" disabled={!canManage} /></div>
        </Card>

        <Card className="ops-panel policy-card" size="small" title={<span className="policy-card-title"><AppIcon name="selection" size={16} />选品风险准入</span>}>
          <p className="wb-note">Case 详情会实时对照实际值给出策略通过、例外或缺数据；例外批准必须填写特批说明。</p>
          <div className="policy-field"><label htmlFor="policy-margin"><b>最低预估毛利率</b><small>低于该值的选品必须特批</small></label><InputNumber id="policy-margin" aria-label="最低预估毛利率（%）" value={marginPercent} onChange={value => setMarginPercent(Number(value ?? 0))} min={0} max={100} step={1} precision={1} addonAfter="%" disabled={!canManage} /></div>
          <div className="policy-field"><label htmlFor="policy-risk"><b>可接受风险上限</b><small>风险项总数超过该值必须特批</small></label><InputNumber id="policy-risk" aria-label="可接受风险上限" value={maxRisk} onChange={value => setMaxRisk(Number(value ?? 0))} min={0} max={100} step={1} addonAfter="项" disabled={!canManage} /></div>
          <div className="policy-preview"><small>生效后的判定</small><div><span>毛利率</span><b>≥ {marginPercent}%</b></div><div><span>风险项</span><b>≤ {maxRisk}</b></div><div><span>例：毛利率 34% / 风险 2</span><Tag color={34 >= marginPercent && 2 <= maxRisk ? 'green' : 'red'}>{34 >= marginPercent && 2 <= maxRisk ? '通过' : '需特批'}</Tag></div></div>
        </Card>
      </div>

      <div className="policy-footer">
        <div>{policy.updated_by ? `最近更新：${policy.updated_by} · ${new Date(policy.updated_at).toLocaleString('zh-CN', { hour12: false })}` : '当前使用系统默认策略'}{!canManage && ' · 当前岗位只读'}{policy.org_id && ` · 组织 ${policy.org_id}`}</div>
        <Button type="primary" loading={saving} disabled={!canManage} onClick={() => void save()}>保存策略</Button>
      </div>
    </>}
  </div>
}
