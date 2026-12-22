export const DEMO_COPY = {
  'en-US': {
    regionLabel: 'Demo mode',
    banner: 'Demo Mode active — exploring with sample data.',
    exit: 'Clear Demo & Use My Data',
    tryDemo: 'Try Live Demo (Sample Data)',
    privacyMicrocopy: 'Local browser processing • No personal data is stored on this site.',
  },
  'pt-BR': {
    regionLabel: 'Modo Demo',
    banner: 'Modo Demo ativo — explorando com dados fictícios.',
    exit: 'Sair da Demo e Usar Meus Dados',
    tryDemo: 'Testar Demo ao Vivo (Dados de Exemplo)',
    privacyMicrocopy: 'Processamento local no navegador • Nenhum dado pessoal é salvo neste site.',
  },
  'es-MX': {
    regionLabel: 'Modo Demo',
    banner: 'Modo Demo activo — explorando con datos de ejemplo.',
    exit: 'Salir de la Demo y Usar Mis Datos',
    tryDemo: 'Probar Demo en Vivo (Datos de Ejemplo)',
    privacyMicrocopy: 'Procesamiento local en el navegador • No se guardan datos personales en este sitio.',
  },
};

export function isDemoRequested() {
  try {
    return new URLSearchParams(window.location.search).get('demo') === '1';
  } catch {
    return false;
  }
}

export function clearDemoQueryParam() {
  try {
    const url = new URL(window.location.href);
    if (!url.searchParams.has('demo')) return;
    url.searchParams.delete('demo');
    const clean = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(null, '', clean);
  } catch {
    // History updates are optional in restricted environments.
  }
}

export function buildDemoJobsSnapshot(nowMs = Date.now()) {
  const hour = 3_600_000;
  return {
    generated: nowMs,
    diagnostics: {
      stages: [
        {label: 'fetched_total', count: 142},
        {label: 'unique_complete', count: 118},
        {label: 'passed_age', count: 96},
        {label: 'passed_mandatory', count: 14},
        {label: 'met_threshold', count: 3},
      ],
      groups: [
        {
          key: 'top_rejections',
          entries: [
            {label: 'title_scope', count: 52},
            {label: 'geo_blocked', count: 21},
            {label: 'old', count: 18},
          ],
        },
        {
          key: 'top_demanded_skills',
          entries: [
            {label: 'typescript', count: 11},
            {label: 'postgresql', count: 9},
            {label: 'aws', count: 8},
          ],
        },
        {
          key: 'top_skill_gaps',
          entries: [
            {label: 'terraform', count: 4},
            {label: 'graphql', count: 3},
          ],
        },
      ],
    },
    matches: [
      {
        title: 'Senior Full-Stack Engineer (TypeScript & Node.js)',
        company: 'Northstar Cloud',
        description_excerpt: 'Design and ship remote-first TypeScript, React, Node.js, PostgreSQL, and AWS services with automated CI/CD, API observability, and deterministic test suites.',
        matchedSkills: ['TypeScript', 'React', 'Node.js', 'PostgreSQL', 'AWS'],
        missingSkills: ['Terraform', 'GraphQL'],
        location: 'Remote — Americas / Global',
        source: 'Greenhouse (Demo)',
        url: 'https://northstar-cloud.example.invalid/jobs/senior-fullstack',
        fit: 88,
        salary: '$140,000 – $165,000 USD',
        found: nowMs - 4 * hour,
        glassdoor: null,
        connectionCount: 3,
        connectionNames: ['Sample Referral A', 'Sample Referral B'],
      },
      {
        title: 'Staff Platform & Full-Stack Engineer',
        company: 'Meridian Data',
        description_excerpt: 'Lead backend APIs in Python and Node.js, React developer tooling, PostgreSQL performance tuning, Docker containers, and Kubernetes reliability across distributed teams.',
        matchedSkills: ['Python', 'Node.js', 'React', 'PostgreSQL', 'Docker'],
        missingSkills: ['Kubernetes'],
        location: 'Remote — Worldwide',
        source: 'Ashby (Demo)',
        url: 'https://meridian-data.example.invalid/jobs/staff-platform',
        fit: 81,
        salary: '$155,000 USD',
        found: nowMs - 18 * hour,
        glassdoor: null,
        connectionCount: 0,
        connectionNames: [],
      },
      {
        title: 'Senior Product Engineer — Developer Experience',
        company: 'Vanguard Telemetry',
        description_excerpt: 'Own end-to-end TypeScript web workflows, accessible design systems, REST APIs, SQL analytics, and automated Playwright testing for a global engineering organization.',
        matchedSkills: ['TypeScript', 'REST APIs', 'SQL'],
        missingSkills: ['Playwright', 'Storybook'],
        location: 'Remote — LATAM / US Timezones',
        source: 'Lever (Demo)',
        url: 'https://vanguard-telemetry.example.invalid/jobs/product-engineer',
        fit: 74,
        salary: null,
        found: nowMs - 36 * hour,
        glassdoor: null,
        connectionCount: 0,
        connectionNames: [],
      },
    ],
  };
}

export function buildDemoAuditSnapshot(nowMs = Date.now()) {
  return {
    generated: nowMs,
    sources: [
      {source: 'Greenhouse (Demo)', status: 'complete', details: 'description', fetched: 64, matched: 1},
      {source: 'Ashby (Demo)', status: 'complete', details: 'description', fetched: 48, matched: 1},
      {source: 'Lever (Demo)', status: 'complete', details: 'description', fetched: 30, matched: 1},
    ],
    skills: [
      {skill: 'typescript, postgresql, aws', title: 'Principal Web Architect', company: 'Helios Systems (Demo)', url: null},
      {skill: 'python, docker, rest api', title: 'Solutions Reliability Engineer', company: 'Cobalt Mesh (Demo)', url: null},
    ],
  };
}

export const DEMO_PROFILE = {
  titles: 'Senior Full-Stack Engineer, Staff Full-Stack Engineer, Senior Software Engineer, Product Engineer',
  skills: 'typescript=6\nreact=6\nnode.js=6\npython=5\npostgresql=5\naws=4\ndocker=4\nrest api=6\nci/cd=5',
  region: 'Remote (Americas / Global)',
  salary: '120000',
  review: [
    'SUMMARY',
    'Senior Full-Stack Engineer with 7+ years building remote-first web platforms and distributed APIs using TypeScript, React, Node.js, Python, PostgreSQL, and AWS.',
    '',
    'EXPERIENCE',
    '- Led migration of customer portal to TypeScript and React, reducing p95 page latency by 38% across 120k monthly users.',
    '- Built idempotent Node.js and Python microservices backed by PostgreSQL and Docker with automated CI/CD pipelines.',
    '- Partnered across product and reliability teams to establish deterministic testing and WCAG 2.2 AA accessibility checks.',
  ].join('\n'),
};

export const DEMO_ATS = {
  contact: 'Alex Rivera (Sample Profile)\nRemote — Americas | portfolio.example.invalid',
  resume: [
    'SUMMARY',
    'Senior Full-Stack Engineer with 7+ years delivering accessible TypeScript, React, Node.js, Python, and PostgreSQL platforms on AWS.',
    '',
    'CORE SKILLS',
    'TypeScript, React, Node.js, Python, PostgreSQL, AWS, Docker, REST APIs, CI/CD, Automated Testing',
    '',
    'EXPERIENCE',
    'Senior Full-Stack Engineer — Orbit Works (2022–Present)',
    '- Architected TypeScript and Node.js billing and reporting APIs handling 1.4M daily requests with 99.95% uptime.',
    '- Built accessible React dashboards with strict CSP and automated Playwright accessibility verification.',
    '- Optimized PostgreSQL queries and AWS container deployments using Docker and CI/CD workflows, cutting compute cost by 27%.',
    '',
    'Full-Stack Engineer — Signal Harbor (2019–2022)',
    '- Developed Python and REST API integrations connecting analytics pipelines to customer-facing web tools.',
    '- Maintained end-to-end automated test coverage across frontend and backend releases.',
  ].join('\n'),
  job: [
    'Senior Full-Stack Engineer (TypeScript & Node.js) — Northstar Cloud',
    'Remote — Americas / Global',
    'Requirements:',
    '- 5+ years of production experience with TypeScript, React, and Node.js.',
    '- Strong PostgreSQL schema design, REST API development, and AWS cloud operations.',
    '- Experience with Docker, CI/CD automation, observability, and Terraform infrastructure as code.',
    '- Bonus: Kubernetes and GraphQL experience in distributed remote teams.',
  ].join('\n'),
};
