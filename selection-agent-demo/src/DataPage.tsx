import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Card, Drawer, Empty, Input, Select, Skeleton, Tag, message } from 'antd'
import type { AuthUser } from './authApi'
import {
  fetchImportedDataset, fetchImportedDatasets, importDataset, previewDatasetCsv, startDatasetSelection, validateDatasetMapping,
  type DatasetDetail, type DatasetPreview, type DatasetSummary, type DatasetValidation,
} from './datasetApi'
import AppIcon from './icons'
import './data.css'

type Props = {
  user: AuthUser
  packId: string
  onOpenCase: (caseId: string) => void
}

const FIELDS = [
  { key: 'sku', label: 'SKU', required: true, hint: '唯一商品编号' },
  { key: 'product_name', label: '商品名称', required: true, hint: '报告与内容中的商品名' },
  { key: 'price', label: '实际售价', required: true, hint: '到手价 / 活动价' },
  { key: 'cost', label: '成本价', required: true, hint: '单件采购成本' },
  { key: 'category', label: '类目', required: false, hint: '默认未分类' },
  { key: 'list_price', label: '吊牌价', required: false, hint: '不填则使用实际售价' },
  { key: 'channel', label: '平台 / 渠道', required: false, hint: '例如淘宝、京东' },
  { key: 'monthly_sales', label: '月销', required: false, hint: '非负整数' },
  { key: 'rating', label: '评分', required: false, hint: '0 - 5 分' },
  { key: 'return_rate', label: '退货率', required: false, hint: '8% 或 0.08' },
  { key: 'stock', label: '库存', required: false, hint: '非负整数' },
  { key: 'supplier', label: '供应商', required: false, hint: '用于来源与风险提示' },
  { key: 'moq', label: '起订量', required: false, hint: '最小采购量' },
  { key: 'lead_time_days', label: '交期天数', required: false, hint: '供应商交期' },
  { key: 'size_chart', label: '尺码表', required: false, hint: '有 / 无' },
  { key: 'compliance_report', label: '合规报告', required: false, hint: '资质或报告编号' },
  { key: 'sample_days', label: '打样天数', required: false, hint: '打样周期' },
]

function qualityColor(score: number): string {
  return score >= 90 ? 'green' : score >= 70 ? 'gold' : 'red'
}

export default function DataPage({ user, packId, onOpenCase }: Props) {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [preview, setPreview] = useState<DatasetPreview | null>(null)
  const [validation, setValidation] = useState<DatasetValidation | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [datasetName, setDatasetName] = useState('')
  const [uploading, setUploading] = useState(false)
  const [validating, setValidating] = useState(false)
  const [importing, setImporting] = useState(false)
  const [detail, setDetail] = useState<DatasetDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [startingId, setStartingId] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
  const canRun = user.permissions.includes('selection:run')

  const load = async () => {
    setLoading(true)
    try { setDatasets((await fetchImportedDatasets()).datasets) }
    catch (err) { message.error((err as Error).message) }
    finally { setLoading(false) }
  }

  useEffect(() => { void load() }, [])

  const chooseFile = async (file?: File) => {
    if (!file) return
    setPreview(null); setValidation(null); setMapping({}); setDatasetName(file.name.replace(/\.csv$/i, '')); setUploading(true)
    try {
      const result = await previewDatasetCsv(file, packId)
      setPreview(result); setValidation(result); setMapping(result.mapping)
    } catch (err) { message.error((err as Error).message); setDatasetName('') }
    finally { setUploading(false) }
  }

  const updateMapping = (key: string, value: string) => {
    setMapping(current => ({ ...current, [key]: value }))
    setValidation(null)
  }

  const validate = async () => {
    if (!preview || validating) return
    setValidating(true)
    try { setValidation(await validateDatasetMapping(preview.upload_id, mapping)) }
    catch (err) { message.error((err as Error).message) }
    finally { setValidating(false) }
  }

  const confirmImport = async () => {
    if (!preview || !validation || importing) return
    setImporting(true)
    try {
      const result = await importDataset(preview.upload_id, datasetName, mapping)
      message.success(`已导入「${result.dataset.name}」，${result.dataset.valid_count} 条有效数据可用于选品`)
      setPreview(null); setValidation(null); setMapping({}); setDatasetName(''); await load()
    } catch (err) { message.error((err as Error).message) }
    finally { setImporting(false) }
  }

  const openDetail = async (datasetId: string) => {
    setDetailLoading(true); setDetail(null)
    try { setDetail((await fetchImportedDataset(datasetId)).dataset) }
    catch (err) { message.error((err as Error).message); setDetailLoading(false); return }
    setDetailLoading(false)
  }

  const startSelection = async (dataset: DatasetSummary) => {
    if (startingId) return
    setStartingId(dataset.id)
    try {
      const result = await startDatasetSelection(dataset.id)
      if (result.task.status === 'failed') { message.error(String(result.task.message || '选品任务执行失败')); return }
      if (result.task.workflow_id) { message.success('选品任务已创建，正在打开对应 Case'); onOpenCase(String(result.task.workflow_id)) }
      else message.info('选品任务已创建，请到任务中心查看执行状态')
    } catch (err) { message.error((err as Error).message) }
    finally { setStartingId('') }
  }

  const requiredFields = FIELDS.filter(field => field.required)
  const optionalFields = FIELDS.filter(field => !field.required)
  const importedRows = datasets.reduce((sum, item) => sum + item.valid_count, 0)
  const totalErrors = datasets.reduce((sum, item) => sum + item.error_count, 0)
  const averageQuality = datasets.length ? datasets.reduce((sum, item) => sum + item.quality_score, 0) / datasets.length : 0

  const mappingSelect = (field: typeof FIELDS[number]) => <Select key={field.key} size="small" aria-label={`${field.label} 映射列`} value={mapping[field.key] || ''} options={[{ value: '', label: '未映射' }, ...(preview?.headers || []).map(header => ({ value: header, label: header }))]} onChange={value => updateMapping(field.key, value)} />

  return <div className="wb-data-page">
    <div className="data-intro">
      <p><b>真实数据接入</b> · 上传商品 CSV，映射字段并逐行校验；只有通过校验的数据会生成选品资料并进入 Case。</p>
      <div className="data-stats"><span><b>{datasets.length}</b> 数据集</span><span><b>{importedRows}</b> 有效行</span><span><b>{averageQuality.toFixed(1)}%</b> 平均质量</span>{totalErrors > 0 && <span className="warn"><b>{totalErrors}</b> 错误行已隔离</span>}</div>
    </div>

    <Alert type="info" showIcon message="导入不会把错误行带入模型：先看原始表头与字段映射，再看逐行错误，最后只导入有效行。缺字段、非法数字、成本高于售价、重复 SKU 都会被标出。" />

    {!canRun && <Alert type="warning" showIcon message="当前岗位没有 selection:run 权限，只能查看已导入数据集，不能上传或发起选品。" />}

    {canRun && <Card className="ops-panel data-import-card" size="small" title={<span className="data-card-title"><AppIcon name="layers" size={16} />导入真实商品 CSV</span>} extra={<><a href="/api/data-imports/template.csv" download>下载 CSV 模板</a><span className="data-sep">·</span><span>当前行业包：{packId}</span></>}>
      <input ref={fileRef} type="file" accept=".csv,text/csv" hidden onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; void chooseFile(file) }} />
      {!preview ? <div className="data-drop">
        <div><b>{uploading ? '正在读取并校验文件…' : '选择一份真实 CSV'}</b><small>支持 UTF-8 / GB18030，首行表头，最多 2000 行；至少有 SKU、商品名称、实际售价、成本价四列。</small></div>
        <Button type="primary" loading={uploading} onClick={() => fileRef.current?.click()}>选择 CSV 上传</Button>
      </div> : <>
        <div className="data-file-bar">
          <div><b>{preview.file_name}</b><small>{preview.row_count} 行数据 · {preview.headers.length} 列 · {preview.valid_count} 行通过 · {preview.invalid_count} 行错误</small></div>
          <div><Button size="small" onClick={() => { setPreview(null); setValidation(null) }}>取消</Button><Button size="small" onClick={() => fileRef.current?.click()}>重新上传</Button></div>
        </div>

        <div className="data-mapping">
          <div className="data-section-title"><b>① 字段映射</b><small>必须明确哪个 CSV 列对应系统字段；系统只按你的映射读取，不做猜测。</small></div>
          <div className="data-mapping-grid">{requiredFields.map(field => <div className="data-map-field" key={field.key}><label><b>{field.label}<em>必填</em></b><small>{field.hint}</small></label>{mappingSelect(field)}</div>)}</div>
          <details className="data-optional"><summary>可选字段映射（{optionalFields.filter(field => mapping[field.key]).length} / {optionalFields.length} 已映射）</summary><div className="data-mapping-grid">{optionalFields.map(field => <div className="data-map-field" key={field.key}><label><b>{field.label}</b><small>{field.hint}</small></label>{mappingSelect(field)}</div>)}</div></details>
          <div className="data-validate-row"><span>{validation ? `已校验 ${preview.row_count} 行` : '映射已修改，需要重新校验后才能导入'}</span><Button type="primary" loading={validating} onClick={() => void validate()}>重新校验映射</Button></div>
        </div>

        {validation && <div className="data-validation">
          <div className="data-section-title"><b>② 校验结果与错误预览</b><small>错误行不会导入；先修正 CSV 或映射，再重新校验。</small></div>
          <div className="data-result-strip">
            <div className="ok"><small>通过</small><strong>{validation.valid_count}</strong><span>可以进入选品</span></div>
            <div className={validation.invalid_count ? 'bad' : ''}><small>错误</small><strong>{validation.invalid_count}</strong><span>行被隔离</span></div>
            <div><small>数据质量</small><strong>{validation.quality_score.toFixed(1)}%</strong><span>有效 / 总行</span></div>
            <div><small>错误消息</small><strong>{validation.error_count}</strong><span>含字段映射问题</span></div>
          </div>
          {validation.missing_required.length > 0 && <Alert type="error" showIcon message={`缺少必填映射：${validation.missing_required.join('、')}。请在上方选择对应列后重新校验。`} />}
          {validation.errors.length > 0 && <div className="data-error-panel"><b>错误明细</b><div>{validation.errors.slice(0, 16).map((item, index) => <div className="data-error-line" key={`${item.row}-${item.field}-${index}`}><Tag color="red">{item.row ? `第 ${item.row} 行` : '映射'}</Tag><code>{item.field}</code><span>{item.message}</span></div>)}</div>{validation.errors.length > 16 && <small>还有 {validation.errors.length - 16} 条错误未展示，导入时仍会隔离。</small>}</div>}
          <div className="data-preview-wrap"><table className="data-preview-table"><thead><tr><th>行</th><th>状态</th><th>SKU</th><th>商品</th><th>售价</th><th>成本</th><th>问题</th></tr></thead><tbody>{validation.preview.slice(0, 10).map(item => <tr key={item.row} className={item.status === 'error' ? 'error' : ''}><td>{item.row}</td><td><Tag color={item.status === 'valid' ? 'green' : 'red'}>{item.status === 'valid' ? '有效' : '错误'}</Tag></td><td>{item.values.sku || '—'}</td><td>{item.values.product_name || '—'}</td><td>{item.values.price || '—'}</td><td>{item.values.cost || '—'}</td><td>{item.errors.map(issue => issue.message).join('；') || '—'}</td></tr>)}</tbody></table></div>

          <div className="data-import-confirm"><div><label htmlFor="dataset-name">数据集名称</label><Input id="dataset-name" value={datasetName} onChange={event => setDatasetName(event.target.value)} maxLength={160} /></div><Button type="primary" size="large" loading={importing} disabled={validation.valid_count === 0 || validation.missing_required.length > 0 || validation.mapping_errors.length > 0} onClick={() => void confirmImport()}>导入 {validation.valid_count} 条有效数据</Button></div>
        </div>}
      </>}
    </Card>}

    <Card className="ops-panel" size="small" title={<span className="data-card-title"><AppIcon name="tasks" size={16} />已导入数据集</span>} extra={<Button size="small" onClick={() => void load()}>刷新</Button>}>
      {loading ? <Skeleton active paragraph={{ rows: 4 }} /> : datasets.length ? <div className="data-table-wrap"><table className="data-table"><thead><tr><th>数据集 / 文件</th><th>有效 / 总行</th><th>质量</th><th>错误</th><th>导入</th><th /></tr></thead><tbody>{datasets.map(item => <tr key={item.id}>
        <td><div className="data-name"><b>{item.name}</b><small>{item.id} · {item.file_name}</small></div></td>
        <td><b>{item.valid_count}</b> / {item.row_count}</td>
        <td><Tag color={qualityColor(item.quality_score)}>{item.quality_score.toFixed(1)}%</Tag></td>
        <td>{item.error_count ? <Tag color="red">{item.error_count} 行</Tag> : <Tag color="green">无</Tag>}</td>
        <td><span>{item.created_by}</span><small>{new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</small></td>
        <td><div className="data-row-actions"><Button size="small" onClick={() => void openDetail(item.id)}>查看数据</Button>{canRun && <Button size="small" type="primary" loading={startingId === item.id} onClick={() => void startSelection(item)}>发起选品</Button>}</div></td>
      </tr>)}</tbody></table></div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有导入真实数据集。上传一份商品 CSV，校验通过后即可发起选品。" />}
    </Card>

    <Drawer open={Boolean(detail) || detailLoading} onClose={() => { setDetail(null); setDetailLoading(false) }} width={760} title="数据集详情">
      {detailLoading || !detail ? <Skeleton active paragraph={{ rows: 8 }} /> : <>
        <div className="data-detail-head"><div><span className="case-eyebrow">DATASET · {detail.id}</span><h2>{detail.name}</h2><p>{detail.file_name} · {detail.valid_count} 条有效数据 / {detail.row_count} 行 · 质量 {detail.quality_score.toFixed(1)}%</p></div>{canRun && <Button type="primary" loading={startingId === detail.id} onClick={() => void startSelection(detail)}>用此数据集发起选品</Button>}</div>
        <Card size="small" title="有效数据预览" className="data-detail-card"><div className="data-preview-wrap"><table className="data-preview-table"><thead><tr><th>SKU</th><th>商品</th><th>类目</th><th>售价</th><th>成本</th><th>渠道</th><th>月销</th></tr></thead><tbody>{detail.rows.slice(0, 10).map(row => <tr key={row.sku}><td>{row.sku}</td><td>{row.product_name}</td><td>{row.category}</td><td>{row.price}</td><td>{row.cost}</td><td>{row.channel}</td><td>{row.monthly_sales ?? '—'}</td></tr>)}</tbody></table></div></Card>
        {detail.errors.length > 0 && <Card size="small" title={`导入时隔离的错误（${detail.errors.length}）`} className="data-detail-card"><div className="data-error-panel"><div>{detail.errors.slice(0, 20).map((item, index) => <div className="data-error-line" key={index}><Tag color="red">{item.row ? `第 ${item.row} 行` : '映射'}</Tag><code>{item.field}</code><span>{item.message}</span></div>)}</div></div></Card>}
        <Card size="small" title="选品资料" className="data-detail-card"><p className="wb-note">导入时已生成标准化价格表与供应商报价，现有选品 Agent 读取这两个文件；数据来源会写入 workflow 和 Case。</p>{detail.selection_files.map(name => <div className="data-file-chip" key={name}><AppIcon name="clip" size={14} />{name}</div>)}</Card>
      </>}
    </Drawer>
  </div>
}
