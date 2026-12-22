// Skills arrive lower-case from the server; these are the names as people write them.
const NAMES = {
  ".net": ".NET", "asp.net": "ASP.NET", "aws": "AWS", "azure devops": "Azure DevOps", "b2b": "B2B", "b2c": "B2C",
  "c#": "C#", "c++": "C++", "cad": "CAD", "cam": "CAM", "ceh": "CEH", "ci/cd": "CI/CD", "cissp": "CISSP", "crm": "CRM",
  "css": "CSS", "defi": "DeFi", "devops": "DevOps", "dotnet": ".NET", "dynamodb": "DynamoDB", "erp": "ERP", "etl": "ETL",
  "f#": "F#", "fastapi": "FastAPI", "gaap": "GAAP", "gcp": "GCP", "generative ai": "Generative AI", "github": "GitHub", "gitlab": "GitLab", "go": "Go",
  "graphql": "GraphQL", "grpc": "gRPC", "gst": "GST", "hris": "HRIS", "hrms": "HRMS", "html": "HTML", "hr management": "HR management",
  "hubspot": "HubSpot", "ifrs": "IFRS", "ios": "iOS", "istqb": "ISTQB", "javascript": "JavaScript", "jquery": "jQuery",
  "junit": "JUnit", "kyc": "KYC", "langchain": "LangChain", "llm": "LLMs", "aml": "AML", "mariadb": "MariaDB", "material ui": "Material UI", "matlab": "MATLAB", "mongodb": "MongoDB",
  "ms excel": "MS Excel", "ms office": "MS Office", "ms project": "MS Project", "mysql": "MySQL", "neo4j": "Neo4j",
  "nextjs": "Next.js", "nft": "NFT", "nlp": "NLP", "nodejs": "Node.js", "nosql": "NoSQL", "numpy": "NumPy", "nuxt": "Nuxt", "objective-c": "Objective-C", "oop": "OOP",
  "opencv": "OpenCV", "owasp": "OWASP", "php": "PHP", "pl/sql": "PL/SQL", "postgresql": "PostgreSQL", "power automate": "Power Automate", "power bi": "Power BI",
  "powershell": "PowerShell", "ppc": "PPC", "pytorch": "PyTorch", "quickbooks": "QuickBooks", "r": "R", "rest api": "REST API",
  "s4hana": "S/4HANA", "sap": "SAP", "sap abap": "SAP ABAP", "sap basis": "SAP Basis", "sap bw": "SAP BW", "sap crm": "SAP CRM",
  "sap fi": "SAP FI", "sap fiori": "SAP Fiori", "sap hana": "SAP HANA", "sap mm": "SAP MM", "sap sd": "SAP SD", "sem": "SEM",
  "seo": "SEO", "sharepoint": "SharePoint", "siem": "SIEM", "sql": "SQL", "sql server": "SQL Server", "sqlite": "SQLite", "sre": "SRE", "ssis": "SSIS",
  "t-sql": "T-SQL", "tcp/ip": "TCP/IP", "tds": "TDS", "tensorflow": "TensorFlow", "testng": "TestNG", "typescript": "TypeScript",
  "uml": "UML", "unix": "Unix", "vpn": "VPN", "web3": "Web3", "websockets": "WebSockets", "winforms": "WinForms", "wpf": "WPF", "xamarin": "Xamarin",
  "scikit-learn": "scikit-learn", "staad pro": "STAAD.Pro", "solidworks": "SolidWorks", "autocad": "AutoCAD",
};

export const skillName = (skill) => NAMES[skill] || skill.charAt(0).toUpperCase() + skill.slice(1);

const GROUPS = [
  ["Languages & frameworks", ["python", "java", "javascript", "typescript", "c", "c++", "c#", "go", "rust", "ruby", "php", "swift",
    "kotlin", "scala", "dart", "perl", "lua", "haskell", "clojure", "elixir", "erlang", "f#", "assembly", "cobol", "objective-c",
    "html", "css", "react", "vue", "angular", "svelte", "nextjs", "nuxt", "django", "flask", "fastapi", "spring", "express",
    "nodejs", "jquery", "bootstrap", "tailwind", "sass", "less", "webpack", "vite", ".net", "dotnet", "asp.net", "entity framework",
    "winforms", "wpf", "graphql", "rest api", "grpc", "websockets", "microservices", "redux", "material ui", "oop", "data structures", "algorithms", "react native", "flutter", "android", "ios", "xamarin",
    "ionic", "mobile development", "solidity", "smart contracts", "bash", "shell", "bash scripting", "powershell"]],
  ["Data & AI", ["machine learning", "deep learning", "neural networks", "nlp", "llm", "langchain", "generative ai", "prompt engineering", "tensorflow", "pytorch", "keras", "scikit-learn",
    "pandas", "numpy", "scipy", "matplotlib", "seaborn", "plotly", "jupyter", "opencv", "r", "matlab", "statistics",
    "data analysis", "data engineering", "data pipeline", "data warehouse", "big data", "hadoop", "spark", "hive", "kafka",
    "airflow", "databricks", "snowflake", "etl", "informatica", "talend", "pentaho", "ssis", "tableau", "power bi", "looker",
    "excel", "ms excel", "google analytics", "forecasting"]],
  ["Databases", ["sql", "mysql", "postgresql", "sqlite", "mongodb", "redis", "cassandra", "dynamodb", "elasticsearch", "oracle",
    "mariadb", "neo4j", "sql server", "t-sql", "pl/sql", "firebase", "supabase", "nosql"]],
  ["Cloud, DevOps & tools", ["aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ansible", "jenkins", "ci/cd", "devops",
    "azure devops", "git", "github", "gitlab", "linux", "unix", "nginx", "apache", "prometheus", "grafana", "sre",
    "site reliability engineering", "jira", "confluence", "postman", "figma", "visual studio", "agile", "scrum",
    "selenium", "cypress", "playwright", "jest", "mocha", "junit", "testng", "cucumber", "manual testing",
    "automation testing", "api testing", "performance testing"]],
  ["Soft skills", ["adaptability", "analytical thinking", "collaboration", "communication", "conflict resolution", "creativity",
    "critical thinking", "decision making", "emotional intelligence", "leadership", "negotiation", "presentation",
    "problem solving", "project management", "strategic thinking", "teamwork", "time management", "mentoring", "training"]],
].map(([name, skills]) => [name, new Set(skills)]);

// Exact names only: matching by substring put every skill containing an "r" (Docker, React…) under Data & AI.
export const skillGroup = (skill) => GROUPS.find(([, skills]) => skills.has(skill))?.[0] || "Other skills";
export const GROUP_ORDER = [...GROUPS.map(([name]) => name), "Other skills"];
