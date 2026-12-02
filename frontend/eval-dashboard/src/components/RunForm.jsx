import { useState } from 'react'

function RunForm({ onSubmit, loading }) {
  const [prompt, setPrompt] = useState('')
  const [modelOutput, setModelOutput] = useState('')
  const [modelName, setModelName] = useState('')

  const handleSubmit = async (event) => {
    event.preventDefault()
    if (loading || !prompt.trim() || !modelOutput.trim() || !modelName.trim()) return
    const saved = await onSubmit(prompt.trim(), modelOutput.trim(), modelName.trim())
    if (saved) {
      setPrompt('')
      setModelOutput('')
    }
  }

  return (
    <form className="panel-card" onSubmit={handleSubmit}>
      <div className="panel-head">
        <h3>New evaluation</h3>
      </div>
      <label>
        Model name
        <input value={modelName} onChange={(e) => setModelName(e.target.value)} required disabled={loading} />
      </label>
      <label>
        Prompt
        <textarea
          value={prompt}
          required
          disabled={loading}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="Type the prompt or test case here"
        />
      </label>
      <label>
        Model output
        <textarea
          value={modelOutput}
          required
          disabled={loading}
          onChange={(e) => setModelOutput(e.target.value)}
          placeholder="Paste the model-generated response here"
        />
      </label>
      <button className="primary-btn" type="submit" disabled={loading || !prompt.trim() || !modelOutput.trim() || !modelName.trim()}>
        {loading ? 'Submitting...' : 'Submit evaluation'}
      </button>
    </form>
  )
}

export default RunForm
