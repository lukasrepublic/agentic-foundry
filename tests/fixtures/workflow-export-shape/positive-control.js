export const meta = {
  name: 'positive-control',
  description: 'A minimal workflow-shaped file: one meta export and a top-level return.',
  phases: [{ title: 'Only', detail: 'returns' }],
}

const answer = await Promise.resolve(42)
return { answer }
