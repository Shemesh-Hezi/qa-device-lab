// Allure Report 3 settings, used by: python run_tests.py ... --allure
// - one self-contained index.html per run, so it opens from disk like the other reports
// - run details (who, when, which app, browser...) at the top: run_tests.py passes them in ALLURE_RUN_INFO
// - history across runs (trend charts, per-test history, flaky detection) in Reports/allure-history.jsonl
let runInfo = {};
try { runInfo = JSON.parse(process.env.ALLURE_RUN_INFO || "{}"); } catch { runInfo = {}; }

export default {
  name: "QA Device Lab",
  variables: runInfo,
  historyPath: "./Reports/allure-history.jsonl",
  historyLimit: 50,
  plugins: {
    awesome: {
      options: {
        singleFile: true,
        reportLanguage: "en",
        reportName: "QA Device Lab",
        groupBy: ["parentSuite", "suite", "subSuite"],   // Unit / BE / UI  >  feature  >  test file
      },
    },
  },
};
