// npm's own version rules, for f2_lag.py: reads {"versions": {pkg: [v, ...]}, "pairs": [[pkg, range, pre], ...]}
// on stdin; writes {"order": {pkg: [v ascending]}, "sat": [[index into order[pkg], ...] | null per pair]}.
// sat is null when the range is not a semver range (workspace:, file:, git URLs, dist-tags, ...).
// pre=false: npm's default -- a prerelease satisfies a range only if the range names a prerelease of the
// same major.minor.patch. pre=true: includePrerelease, the rule DSH's own compatibility check uses
// (dsh-app-boot, plugin-compatibility: semver.satisfies(runtime, range, { includePrerelease: true })).
const semver = require('semver')
let raw = ''
process.stdin.on('data', (c) => { raw += c })
process.stdin.on('end', () => {
  const input = JSON.parse(raw)
  const order = {}
  for (const [pkg, vs] of Object.entries(input.versions)) {
    order[pkg] = vs.filter((v) => semver.valid(v)).sort(semver.compare)
  }
  const sat = input.pairs.map(([pkg, range, pre]) => {
    if (semver.validRange(range) === null) return null
    const vs = order[pkg] || []
    const hit = []
    for (let i = 0; i < vs.length; i++) if (semver.satisfies(vs[i], range, { includePrerelease: !!pre })) hit.push(i)
    return hit
  })
  process.stdout.write(JSON.stringify({ order, sat }))
})
