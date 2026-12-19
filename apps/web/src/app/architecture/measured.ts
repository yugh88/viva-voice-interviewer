// Values measured in our own deployment. null = not measured yet (the page then says so).
export const MEASURED: { cpu_pct_per_session: number | null; cpu_pct_per_worker: number; measured_on: string; method: string } = {
  cpu_pct_per_session: null,
  cpu_pct_per_worker: 400,
  measured_on: "",
  method: "",
};
