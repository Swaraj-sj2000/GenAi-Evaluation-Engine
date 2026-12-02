import { useState, useEffect, useCallback } from 'react'
import { getRuns, submitRun, triggerEval, deleteRun, updateRun, logout, getMe } from '../services/api'
import RunForm from './RunForm'
import RunList from './RunList'
import RunDetail from './RunDetail'

function Dashboard({ token, onLogout }) {
  const [runs, setRuns] = useState([])
  const [username, setUsername] = useState('')
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [selectedRun, setSelectedRun] = useState(null)
  const [loading, setLoading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')

  const loadRuns = useCallback(async () => {
    setLoading(true)
    try {
      const data = await getRuns(token)
      setRuns(data)
      setSelectedRun((selected) => selected ? data.find((run) => run.id === selected.id) || selected : null)
    } catch (err) {
      setError(err.message || 'Unable to load runs.')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => {
    if (!token) return
    let cancelled = false
    let timer

    const refresh = async () => {
      try {
        const data = await getRuns(token)
        if (cancelled) return
        setRuns(data)
        setSelectedRun((selected) => selected ? data.find((run) => run.id === selected.id) || selected : null)
      } catch (err) {
        if (!cancelled) setError(err.message || 'Unable to refresh run status.')
      } finally {
        if (!cancelled) timer = setTimeout(refresh, 5000)
      }
    }

    Promise.all([getMe(token), getRuns(token)])
      .then(([userData, runsData]) => {
        if (cancelled) return
        setUsername(userData.username)
        setRuns(runsData)
      })
      .catch((err) => {
        if (cancelled) return
        setError(err.message || 'Unable to load dashboard data.')
      })
      .finally(() => {
        if (!cancelled) timer = setTimeout(refresh, 5000)
      })

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [token])

  const handleLogout = async () => {
    try {
      await logout(token)
    } catch {
      console.warn('Logout failed, clearing local session anyway.')
    } finally {
      onLogout()
    }
  }

  const handleCreateRun = async (prompt, modelOutput, modelName) => {
    setError('')
    setMessage('Submitting run...')
    setSubmitting(true)
    let savedRun

    try {
      const run = await submitRun(token, prompt, modelOutput, modelName)
      savedRun = run
      setRuns((current) => [run, ...current.filter((item) => item.id !== run.id)])
      setSelectedRun(run)
      setMessage(`Run #${run.id} created. Starting evaluation...`)
      await triggerEval(token, run.id)
      setMessage(`Run #${run.id} queued for evaluation.`)
      await loadRuns()
      return true
    } catch (err) {
      setError(savedRun ? `Run #${savedRun.id} was saved, but evaluation could not start: ${err.message}` : err.message || 'Failed to submit the run.')
      setMessage('')
      if (savedRun) await loadRuns()
      return Boolean(savedRun)
    } finally {
      setSubmitting(false)
    }
  }

  const handleEvaluateRun = async (runId) => {
    setError('')
    setMessage(`Starting evaluation for run #${runId}...`)

    try {
      await triggerEval(token, runId)
      setMessage(`Run #${runId} queued for evaluation.`)
      await loadRuns()
    } catch (err) {
      setError(err.message || 'Failed to start evaluation.')
      setMessage('')
      throw err
    }
  }

  const handleDeleteRun = async (runId) => {
    setError('')
    setMessage('Deleting run...')

    try {
      await deleteRun(token, runId)
      setMessage(`Run #${runId} deleted.`)
      setSelectedRun(null)
      loadRuns()
    } catch (err) {
      setError(err.message || 'Failed to delete the run.')
      setMessage('')
    }
  }

  const handleUpdateRun = async (runId, updates) => {
    setError('')
    setMessage('Saving updates...')

    try {
      const updatedRun = await updateRun(token, runId, updates)
      setMessage(`Run #${runId} updated.`)
      setSelectedRun(updatedRun)
      loadRuns()
      return updatedRun
    } catch (err) {
      setError(err.message || 'Failed to update the run.')
      setMessage('')
      throw err
    }
  }

  const filteredRuns = runs.filter((run) => {
    const status = run.status || 'pending'
    const matchesStatus = filter === 'all' || status === filter
    const text = `${run.id} ${status} ${run.model_name || ''} ${run.prompt || ''} ${run.model_output || ''}`.toLowerCase()
    return matchesStatus && text.includes(query.trim().toLowerCase())
  })

  const activeRuns = runs.filter((run) => ['queued', 'running'].includes(run.status)).length
  const completedRuns = runs.filter((run) => run.status === 'completed').length
  const failedRuns = runs.filter((run) => run.status === 'failed').length

  return (
    <div className="page-shell dashboard-page">
      <header className="topbar">
        <div>
          <h1>Eval Engine</h1>
          <p className="small-label">{username || 'Loading account...'}</p>
        </div>
        <div className="topbar-actions">
          <button className="ghost-btn" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </header>

      <section className="panel-row">
        <div className="summary-card">
          <span className="summary-title">Total runs</span>
          <strong>{runs.length}</strong>
        </div>
        <div className="summary-card">
          <span className="summary-title">In progress</span>
          <strong>{activeRuns}</strong>
        </div>
        <div className="summary-card">
          <span className="summary-title">Completed</span>
          <strong>{completedRuns}</strong>
        </div>
        <div className="summary-card">
          <span className="summary-title">Failed</span>
          <strong>{failedRuns}</strong>
        </div>
      </section>

      <section className="grid-layout">
        <div className="left-panel">
          <RunForm onSubmit={handleCreateRun} loading={submitting} />

          <div className="status-panel">
            {message && <div className="alert info-alert">{message}</div>}
            {error && <div className="alert error-alert">{error}</div>}
          </div>

          <div className="runs-panel">
            <div className="panel-head">
              <h3>Run history</h3>
              <button className="text-btn" onClick={loadRuns} disabled={loading}>
                {loading ? 'Refreshing...' : 'Refresh'}
              </button>
            </div>
            <div className="history-tools">
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search prompt, output, model, or ID"
                aria-label="Search runs"
              />
              <select aria-label="Run status" value={filter} onChange={(event) => setFilter(event.target.value)}>
                <option value="all">All statuses</option>
                <option value="pending">Pending</option>
                <option value="queued">Queued</option>
                <option value="running">Running</option>
                <option value="completed">Completed</option>
                <option value="failed">Failed</option>
              </select>
            </div>
            <RunList
              runs={filteredRuns}
              selectedRunId={selectedRun?.id}
              onSelect={setSelectedRun}
            />
          </div>
        </div>

        <div className="right-panel">
          <RunDetail
            key={selectedRun ? selectedRun.id : 'empty-run'}
            run={selectedRun}
            onDelete={handleDeleteRun}
            onUpdate={handleUpdateRun}
            onEvaluate={handleEvaluateRun}
          />
        </div>
      </section>
    </div>
  )
}

export default Dashboard
