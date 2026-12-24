import axios from "axios";

// Same origin everywhere: nginx in production, the Vite proxy in development, so the API needs no CORS.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api";

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    "Content-Type": "application/json",
  },
});

// Send the login token with every request; on 401 the session is gone, so log out.
api.interceptors.request.use((config) => {
  const token = localStorage.getItem("token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401 && !error.config.url.startsWith("/auth/")) {
      localStorage.removeItem("token");
      localStorage.removeItem("user");
      window.location.href = `/login${window.location.hash}`; // an email's link to the tracker still opens it after signing in
    }
    return Promise.reject(error);
  }
);

// The server's message for a failed call, or the fallback when there is none (e.g. network error, nginx 429 page).
export const errorMessage = (err, fallback) =>
  typeof err.response?.data?.detail === "string" ? err.response.data.detail : fallback;

export const MAX_PDF_BYTES = 10 * 1024 * 1024; // as MAX_UPLOAD_BYTES in the backend

// Authentication API (using existing backend endpoints)
export const authAPI = {
  register: (data) => api.post("/auth/register", data),

  login: (email, password) => {
    const form = new URLSearchParams();
    form.append("username", email);
    form.append("password", password);
    return api.post("/auth/login", form, {
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    });
  },

  forgotPassword: (email) => api.post("/auth/forgot-password", { email }),

  resetPassword: (token, password) => api.post("/auth/reset-password", { token, password }),
  signUpRole: (token) => api.post("/auth/sign-up-role", { token }),
  confirmSignUp: (token, password) => api.post("/auth/confirm-sign-up", { token, password }),

  config: () => api.get("/auth/config"),
  google: (credential, role) => api.post("/auth/google", { credential, role }),
};

// Account API
export const accountAPI = {
  get: () => api.get("/users/me"),
  rename: (name) => api.patch("/users/me", { name }),
  changePassword: (current_password, new_password) => api.put("/users/me/password", { current_password, new_password }),
  changeEmail: (email, password) => api.put("/users/me/email", { email, password }),
  remove: (email, password) => api.delete("/users/me", { data: { email, password } }),
  signOutEverywhere: () => api.post("/users/me/sign-out-everywhere"),
  linkGithub: (username) => api.put("/users/me/github", { username }), // "" unlinks
};

// Application tracker API
export const applicationsAPI = {
  list: () => api.get("/applications"),
  create: (data) => api.post("/applications", data),
  get: (id) => api.get(`/applications/${id}`),
  update: (id, data) => api.patch(`/applications/${id}`, data),
  delete: (id) => api.delete(`/applications/${id}`),
  rescore: () => api.post("/applications/rescore"),
  tailor: (id) => api.post(`/applications/${id}/tailor`),
  startInterview: (id) => api.post(`/applications/${id}/interview`),
  answerInterview: (id, index, answer) => api.post(`/applications/${id}/interview/${index}/answer`, { answer }),
  messages: (id) => api.get(`/applications/${id}/messages`),
  reply: (id, message) => api.post(`/applications/${id}/messages`, { message }),
};

// Learning plan API
export const learningAPI = {
  get: () => api.get("/learning-plan"),
  plan: (skill) => api.post("/learning-plan/plan", { skill }),
  setLearned: (skill, learned) => api.put("/learning-plan/learned", { skill, learned }),
};

// Account preferences API
export const preferencesAPI = {
  get: () => api.get("/users/me/preferences"),
  set: (data) => api.put("/users/me/preferences", data),
};

// Resume API
export const resumeAPI = {
  upload: (file) => {
    const formData = new FormData();
    formData.append("file", file);
    return api.post("/upload-resume/", formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },
  
  use: (resumeId) => api.put(`/resumes/${resumeId}/active`), // match scores and the AI tools follow it

  getById: (resumeId) => api.get(`/resumes/${resumeId}`),
  
  getUserResumes: (userId) => api.get(`/users/${userId}/resumes`),
  
  getRecommendations: (resumeId) => api.get(`/resumes/${resumeId}/recommendations`),

  applyToJob: (resumeId, jobId) => api.post(`/resumes/${resumeId}/apply/${jobId}`),
  
  withdrawFromJob: (resumeId, jobId) => api.post(`/resumes/${resumeId}/withdraw/${jobId}`),
  
  delete: (resumeId) => api.delete(`/resumes/${resumeId}`),

  getPdf: (resumeId) => api.get(`/resumes/${resumeId}/pdf`, { responseType: "blob" }),
  
  getFeedback: (resumeId, data) => api.post(`/resumes/${resumeId}/feedback`, data),
  getSkillGaps: (resumeId, jobDescription) => api.post(`/resumes/${resumeId}/skill-gaps`, { job_description: jobDescription }),
};

// Jobs API
export const jobsAPI = {
  getAll: () => api.get("/jobs/"),
  
  create: (data) => api.post("/jobs/", data),

  update: (jobId, data) => api.put(`/jobs/${jobId}`, data),
  setClosed: (jobId, closed) => api.put(`/jobs/${jobId}/closed`, { closed }),
  
  delete: (jobId) => api.delete(`/jobs/${jobId}`),
  
  getCandidates: (jobId) => api.get(`/jobs/${jobId}/candidates`),
    
  uploadCandidates: (jobId, files) => {
    const formData = new FormData();
    Array.from(files).forEach((file) => {
      formData.append("files", file);
    });
    return api.post(`/jobs/${jobId}/upload-candidates`, formData, {
      headers: {
        "Content-Type": "multipart/form-data",
      },
    });
  },
  
  getMessages: (jobId, resumeId) => api.get(`/jobs/${jobId}/candidates/${resumeId}/messages`),
  messageCandidate: (jobId, resumeId, message) => api.post(`/jobs/${jobId}/candidates/${resumeId}/message`, { message }),
  removeCandidate: (jobId, resumeId) => api.delete(`/jobs/${jobId}/candidates/${resumeId}`), // CVs the recruiter uploaded
  updateCandidateStatus: (jobId, resumeId, status) => 
    api.put(`/jobs/${jobId}/candidates/${resumeId}/status`, { status }),
  saveNote: (jobId, resumeId, note) => api.put(`/jobs/${jobId}/candidates/${resumeId}/note`, { note }),
};

// Live Jobs API
export const getLiveJobs = (resumeId, location = 'in', limit = 20, refresh = false) =>
  api.get(`/resumes/${resumeId}/live-jobs`, { params: { location, limit, refresh } });
