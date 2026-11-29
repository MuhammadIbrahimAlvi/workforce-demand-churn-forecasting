import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.*;
import java.util.regex.Pattern;

/**
 * DataCombiner - combines the Kaggle "LinkedIn Job Postings" files into the project's target schema:
 *
 *   Client | Yearly Revenue | Year | Designation Level | Stack | Resource Count
 *
 * Run (Java 11+, no build tool or libraries needed):
 *   java DataCombiner.java <archiveDir> <outputDir> [--include-non-tech]
 *
 * Every step is written to <outputDir>/combine_report.txt (file sizes, columns, row counts, join match rates,
 * dropped rows with reasons, mapping rule hit counts, final distributions, data limitations) so the whole
 * process can be shown to an advisor. Job-level traceability is in postings_enriched.csv.
 *
 * Important: the Kaggle data has NO revenue and NO headcount-by-stack. "Resource Count" here is the number of job
 * postings (open roles) = hiring-demand proxy. "Yearly Revenue" is written as NA.
 */
public class DataCombiner {

    // ====================================================================================== CLI
    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println("Usage: java DataCombiner.java <archiveDir> <outputDir> [--include-non-tech]");
            System.exit(1);
        }
        boolean includeNonTech = Arrays.asList(args).contains("--include-non-tech");
        new DataCombiner(Paths.get(args[0]), Paths.get(args[1]), includeNonTech).run();
    }

    // ====================================================================================== constants
    static final String SEP = "\u0001";
    static final String REVENUE_NA = "NA";
    static final String NON_TECH = "Non-Tech";
    static final String[] LEVEL_ORDER = {"Architect", "Senior", "Mid", "Junior", "Management", "Unspecified"};

    // ====================================================================================== state
    private final Path in, out;
    private final boolean includeNonTech;
    private AuditLog log;

    private final Map<String, String> skillNames = new HashMap<>();
    private final Map<String, String> industryNames = new HashMap<>();
    private final Map<String, Company> companies = new HashMap<>();
    private final Map<String, List<String>> companyIndustries = new HashMap<>();
    private final Map<String, long[]> employeeCounts = new HashMap<>(); // {count, followers, time}
    private final Map<String, List<String>> jobSkills = new HashMap<>();
    private final Map<String, List<String>> jobIndustries = new HashMap<>();

    private final Set<String> seenJobs = new HashSet<>();
    private final Map<String, String> clientNames = new HashMap<>();
    private final Map<String, Agg> aggs = new HashMap<>();

    private final Counter dropReasons = new Counter();
    private final Counter yearCounts = new Counter();
    private final Counter allLevelCounts = new Counter();
    private final Counter allStackCounts = new Counter();
    private final Counter stackSourceCounts = new Counter();
    private final Counter levelSourceCounts = new Counter();
    private final Counter ruleHits = new Counter();
    private final Counter misc = new Counter();

    private BufferedWriter enrichedW, droppedW;

    DataCombiner(Path in, Path out, boolean includeNonTech) {
        this.in = in;
        this.out = out;
        this.includeNonTech = includeNonTech;
    }

    // ====================================================================================== main flow
    void run() throws IOException {
        Files.createDirectories(out);
        log = new AuditLog(out.resolve("combine_report.txt"));
        try {
            log.title("WORKFORCE DEMAND - DATA COMBINATION REPORT");
            log.info("Run started      : " + Instant.now());
            log.info("Java             : " + System.getProperty("java.version"));
            log.info("Input folder     : " + in.toAbsolutePath());
            log.info("Output folder    : " + out.toAbsolutePath());
            log.info("Include non-tech : " + includeNonTech + "  (default false = only technology roles go to the main output)");
            checkFiles();
            loadLookups();
            processPostings();
            writeOutputs();
            log.info("");
            log.info("DONE. Report: " + out.resolve("combine_report.txt").toAbsolutePath());
        } finally {
            log.close();
        }
    }

    private Path p(String rel) {
        return in.resolve(rel);
    }

    // ---------------------------------------------------------------------------------- step 0
    private void checkFiles() throws IOException {
        log.section("STEP 0 - Input files found");
        String[] files = {"postings.csv", "companies/companies.csv", "companies/company_industries.csv",
                "companies/company_specialities.csv", "companies/employee_counts.csv", "jobs/benefits.csv",
                "jobs/job_industries.csv", "jobs/job_skills.csv", "jobs/salaries.csv", "mappings/industries.csv",
                "mappings/skills.csv"};
        boolean missing = false;
        for (String f : files) {
            Path fp = p(f);
            if (Files.isRegularFile(fp)) {
                log.info(String.format("  %-36s %,15d bytes", f, Files.size(fp)));
            } else {
                log.warn("  MISSING: " + f);
                missing = true;
            }
        }
        if (missing) throw new IOException("One or more input files are missing - see report");
        log.info("Files NOT used in the output (profiled only): companies/company_specialities.csv, jobs/benefits.csv, jobs/salaries.csv");
        log.info("  Reason: not part of the target schema; salary comes from postings.normalized_salary (USD rows only).");
    }

    // ---------------------------------------------------------------------------------- step 1
    private void loadLookups() throws IOException {
        log.section("STEP 1 - Load lookup / mapping tables");

        ReadStats s = readCsv(p("mappings/skills.csv"), new String[]{"skill_abr", "skill_name"},
                r -> skillNames.put(r.t("skill_abr"), r.t("skill_name")));
        logRead("mappings/skills.csv", s, "skill_abr -> skill_name, entries=" + skillNames.size());

        s = readCsv(p("mappings/industries.csv"), new String[]{"industry_id", "industry_name"},
                r -> industryNames.put(r.t("industry_id"), r.t("industry_name")));
        logRead("mappings/industries.csv", s, "industry_id -> industry_name, entries=" + industryNames.size());

        s = readCsv(p("companies/companies.csv"), new String[]{"company_id", "name", "company_size", "country", "state", "city"}, r -> {
            Company c = new Company();
            c.id = normId(r.t("company_id"));
            c.name = r.t("name");
            c.size = r.t("company_size");
            c.country = r.t("country");
            if (companies.put(c.id, c) != null) misc.inc("companies.csv duplicate company_id");
        });
        logRead("companies/companies.csv", s, "company_id -> name/size/country, distinct companies=" + companies.size());

        s = readCsv(p("companies/company_industries.csv"), new String[]{"company_id", "industry"}, r ->
                companyIndustries.computeIfAbsent(normId(r.t("company_id")), k -> new ArrayList<>()).add(r.t("industry")));
        logRead("companies/company_industries.csv", s, "companies with industry info=" + companyIndustries.size());

        s = readCsv(p("companies/employee_counts.csv"), new String[]{"company_id", "employee_count", "follower_count", "time_recorded"}, r -> {
            String id = normId(r.t("company_id"));
            long t = parseLong(r.t("time_recorded"));
            long[] cur = employeeCounts.get(id);
            if (cur != null) misc.inc("employee_counts.csv extra snapshot rows (older/duplicate)");
            if (cur == null || t >= cur[2]) {
                employeeCounts.put(id, new long[]{parseLong(r.t("employee_count")), parseLong(r.t("follower_count")), t});
            }
        });
        logRead("companies/employee_counts.csv", s, "kept latest snapshot per company, companies=" + employeeCounts.size()
                + ", discarded older/duplicate rows=" + misc.get("employee_counts.csv extra snapshot rows (older/duplicate)"));

        s = readCsv(p("jobs/job_skills.csv"), new String[]{"job_id", "skill_abr"}, r -> {
            String abr = r.t("skill_abr");
            if (!skillNames.containsKey(abr)) misc.inc("job_skills.csv skill_abr not in skills mapping: " + abr);
            jobSkills.computeIfAbsent(r.t("job_id"), k -> new ArrayList<>()).add(skillNames.getOrDefault(abr, abr));
        });
        logRead("jobs/job_skills.csv", s, "jobs with skill tags=" + jobSkills.size());

        s = readCsv(p("jobs/job_industries.csv"), new String[]{"job_id", "industry_id"}, r -> {
            String id = r.t("industry_id");
            if (!industryNames.containsKey(id)) misc.inc("job_industries.csv industry_id not in industries mapping: " + id);
            jobIndustries.computeIfAbsent(r.t("job_id"), k -> new ArrayList<>()).add(industryNames.getOrDefault(id, id));
        });
        logRead("jobs/job_industries.csv", s, "jobs with industry tags=" + jobIndustries.size());

        for (Map.Entry<String, Long> e : misc.entrySet()) {
            if (e.getKey().contains("not in")) log.warn("  unmapped code -> " + e.getKey() + " (" + e.getValue() + " rows)");
        }
    }

    // ---------------------------------------------------------------------------------- step 2
    private void processPostings() throws IOException {
        log.section("STEP 2 - Process postings.csv (main fact table, one row per job posting)");
        enrichedW = writer(out.resolve("postings_enriched.csv"));
        droppedW = writer(out.resolve("dropped_postings.csv"));
        line(enrichedW, "job_id", "client_key", "client_name", "title", "year", "year_source", "experience_level_raw",
                "designation_level", "level_source", "stack", "stack_source", "stack_rule", "skills", "job_industries",
                "company_industries", "is_consultancy", "normalized_salary_usd", "included_in_output");
        line(droppedW, "job_id", "reason", "company_name", "title");

        ReadStats s = readCsv(p("postings.csv"), new String[]{"job_id", "company_name", "title", "description", "company_id",
                "formatted_experience_level", "listed_time", "original_listed_time", "normalized_salary", "currency"}, this::handlePosting);
        enrichedW.close();
        droppedW.close();
        logRead("postings.csv", s, "");

        long kept = misc.get("postings kept");
        log.info("  Postings read (data rows)            : " + String.format("%,d", s.rows));
        log.info("  Malformed rows skipped by parser     : " + String.format("%,d", s.malformed));
        log.info("  Postings kept (written to enriched)  : " + String.format("%,d", kept));
        log.info("  Postings dropped                     : " + String.format("%,d", dropReasons.total()));
        for (Map.Entry<String, Long> e : dropReasons.entrySet()) log.info("      dropped - " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        log.info("");
        log.info("  JOIN postings -> companies.csv (by company_id)");
        log.info("      postings with a company_id           : " + String.format("%,d", misc.get("has company_id")));
        log.info("      ...found in companies.csv            : " + String.format("%,d", misc.get("company_id matched companies.csv")));
        log.info("      ...NOT found (name taken from posting): " + String.format("%,d", misc.get("company_id not in companies.csv")));
        log.info("      no company_id, used posting's name   : " + String.format("%,d", misc.get("no company_id, name only")));
        log.info("      company_id normalised (stripped '.0'): " + String.format("%,d", misc.get("company_id had .0 suffix")));
        log.info("  JOIN postings -> job_skills.csv / job_industries.csv (by job_id)");
        log.info("      kept postings with >=1 skill tag     : " + String.format("%,d", misc.get("kept with skills")));
        log.info("      kept postings with >=1 industry tag  : " + String.format("%,d", misc.get("kept with job industries")));
        log.info("  JOIN postings -> company_industries.csv (by company_id)");
        log.info("      kept postings whose company has industry info: " + String.format("%,d", misc.get("kept with company industries")));
        long orphanSk = 0, orphanInd = 0;
        for (String id : jobSkills.keySet()) if (!seenJobs.contains(id)) orphanSk++;
        for (String id : jobIndustries.keySet()) if (!seenJobs.contains(id)) orphanInd++;
        log.info("  Orphan check (lookup job_ids with no posting): job_skills=" + orphanSk + ", job_industries=" + orphanInd);
        log.info("");
        log.info("  Year derived from listed_time (fallback original_listed_time); fallback used: " + misc.get("year from original_listed_time"));
        for (Map.Entry<String, Long> e : yearCounts.entrySet()) log.info("      year " + e.getKey() + ": " + String.format("%,d", e.getValue()) + " postings");
        log.info("");
        log.info("  Designation level - how it was decided (all kept postings)");
        for (Map.Entry<String, Long> e : levelSourceCounts.entrySet()) log.info("      " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        log.info("  Stack - how it was decided (all kept postings)");
        for (Map.Entry<String, Long> e : stackSourceCounts.entrySet()) log.info("      " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        log.info("  Stack rule hit counts (title rules; top 25)");
        int n = 0;
        for (Map.Entry<String, Long> e : ruleHits.sortedByValueDesc()) {
            if (n++ >= 25) break;
            log.info(String.format("      %,8d  %s", e.getValue(), e.getKey()));
        }
        log.info("  Stack distribution across ALL kept postings (before tech filter)");
        for (Map.Entry<String, Long> e : allStackCounts.sortedByValueDesc()) log.info(String.format("      %-16s %,9d", e.getKey(), e.getValue()));
        log.info("  Non-tech postings excluded from main output: " + String.format("%,d", misc.get("excluded non-tech")));
    }

    private void handlePosting(Row r) throws IOException {
        long seen = misc.inc("postings seen");
        if (seen % 25000 == 0) log.progress("      ... " + String.format("%,d", seen) + " postings processed");

        String jobId = r.t("job_id");
        String title = r.t("title");
        String pName = r.t("company_name");
        if (jobId.isEmpty()) { drop(jobId, "missing_job_id", pName, title); return; }
        if (!seenJobs.add(jobId)) { drop(jobId, "duplicate_job_id", pName, title); return; }

        String rawCid = r.t("company_id");
        String cid = normId(rawCid);
        if (cid.isEmpty() && pName.isEmpty()) { drop(jobId, "no_company_id_and_no_name", pName, title); return; }

        Integer year = yearOf(r.t("listed_time"));
        String yearSource = "listed_time";
        if (year == null) {
            year = yearOf(r.t("original_listed_time"));
            yearSource = "original_listed_time";
            if (year != null) misc.inc("year from original_listed_time");
        }
        if (year == null) { drop(jobId, "no_valid_date", pName, title); return; }

        // ---- client resolution (join to companies.csv)
        String clientKey, clientName;
        Company co = null;
        if (!cid.isEmpty()) {
            misc.inc("has company_id");
            if (rawCid.endsWith(".0")) misc.inc("company_id had .0 suffix");
            clientKey = cid;
            co = companies.get(cid);
            if (co != null) { misc.inc("company_id matched companies.csv"); clientName = co.name; }
            else { misc.inc("company_id not in companies.csv"); clientName = pName; }
        } else {
            misc.inc("no company_id, name only");
            clientKey = "NAME::" + pName.toLowerCase(Locale.ROOT);
            clientName = pName;
        }
        if (clientName.isEmpty()) clientName = pName.isEmpty() ? "(unknown " + clientKey + ")" : pName;
        clientNames.put(clientKey, clientName);

        // ---- classification
        String[] lv = Classifier.level(title, r.t("formatted_experience_level"));
        Classifier.Cls st = Classifier.stack(title, r.get("description"));
        allLevelCounts.inc(lv[0]);
        allStackCounts.inc(st.stack);
        levelSourceCounts.inc(lv[1]);
        stackSourceCounts.inc(st.source);
        if (st.rule != null) ruleHits.inc(st.rule);

        List<String> sk = jobSkills.get(jobId);
        List<String> ji = jobIndustries.get(jobId);
        List<String> ci = cid.isEmpty() ? null : companyIndustries.get(cid);
        if (sk != null) misc.inc("kept with skills");
        if (ji != null) misc.inc("kept with job industries");
        if (ci != null) misc.inc("kept with company industries");
        String consult = isConsultancy(ci);

        double salary = Double.NaN;
        if ("USD".equalsIgnoreCase(r.t("currency"))) {
            try {
                double d = Double.parseDouble(r.t("normalized_salary"));
                if (d > 0 && d < 10_000_000) salary = d;
            } catch (NumberFormatException ignored) { }
        }

        boolean included = includeNonTech || !st.stack.equals(NON_TECH);
        misc.inc("postings kept");
        yearCounts.inc(String.valueOf(year));
        if (!included) misc.inc("excluded non-tech");

        line(enrichedW, jobId, clientKey, clientName, title, String.valueOf(year), yearSource, r.t("formatted_experience_level"),
                lv[0], lv[1], st.stack, st.source, st.rule == null ? "" : st.rule,
                sk == null ? "" : String.join("; ", sk), ji == null ? "" : String.join("; ", ji),
                ci == null ? "" : String.join("; ", ci), consult,
                Double.isNaN(salary) ? "" : String.format(Locale.ROOT, "%.0f", salary), included ? "Y" : "N");

        if (included) {
            String key = clientKey + SEP + year + SEP + lv[0] + SEP + st.stack;
            Agg a = aggs.computeIfAbsent(key, k -> new Agg());
            a.count++;
            if (!Double.isNaN(salary)) { a.salSum += salary; a.salN++; }
        }
    }

    private void drop(String jobId, String reason, String company, String title) throws IOException {
        dropReasons.inc(reason);
        line(droppedW, jobId, reason, company, title);
    }

    private static String isConsultancy(List<String> industries) {
        if (industries == null) return "Unknown";
        for (String i : industries) if (i.toLowerCase(Locale.ROOT).contains("consult")) return "Y";
        return "N";
    }

    // ---------------------------------------------------------------------------------- step 3
    private void writeOutputs() throws IOException {
        log.section("STEP 3 - Aggregate and write outputs");

        List<OutRow> rows = new ArrayList<>();
        Map<String, Long> clientYearTotal = new HashMap<>();
        Map<String, Long> clientTotal = new HashMap<>();
        for (Map.Entry<String, Agg> e : aggs.entrySet()) {
            String[] k = e.getKey().split(SEP, -1);
            OutRow o = new OutRow();
            o.clientKey = k[0]; o.year = k[1]; o.level = k[2]; o.stack = k[3];
            o.clientName = clientNames.getOrDefault(o.clientKey, o.clientKey);
            o.count = e.getValue().count; o.salSum = e.getValue().salSum; o.salN = e.getValue().salN;
            rows.add(o);
            clientYearTotal.merge(o.clientKey + SEP + o.year, o.count, Long::sum);
            clientTotal.merge(o.clientKey, o.count, Long::sum);
        }
        rows.sort((a, b) -> {
            int c = a.clientName.compareToIgnoreCase(b.clientName);
            if (c != 0) return c;
            c = a.clientKey.compareTo(b.clientKey);
            if (c != 0) return c;
            c = a.year.compareTo(b.year);
            if (c != 0) return c;
            c = Integer.compare(levelRank(a.level), levelRank(b.level));
            if (c != 0) return c;
            return a.stack.compareTo(b.stack);
        });

        // ---- main file + consultancy-only file
        Path mainP = out.resolve("workforce_demand.csv");
        Path consP = out.resolve("workforce_demand_consultancies.csv");
        String[] header = {"Client", "Client ID", "Yearly Revenue (USD)", "Year", "Designation Level", "Stack", "Resource Count",
                "Client Year Total Resource Count", "Employee Count (latest snapshot)", "Company Size Code", "Company Industries",
                "Is Consultancy", "Country", "Avg Normalized Salary (USD/yr)", "Postings With Salary"};
        long mainRows = 0, consRows = 0;
        try (BufferedWriter w = writer(mainP); BufferedWriter wc = writer(consP)) {
            line(w, (Object[]) header);
            line(wc, (Object[]) header);
            for (OutRow o : rows) {
                String cid = o.clientKey.startsWith("NAME::") ? "" : o.clientKey;
                Company co = cid.isEmpty() ? null : companies.get(cid);
                long[] emp = cid.isEmpty() ? null : employeeCounts.get(cid);
                List<String> ci = cid.isEmpty() ? null : companyIndustries.get(cid);
                String consult = isConsultancy(ci);
                String[] f = {o.clientName, cid, REVENUE_NA, o.year, o.level, o.stack, String.valueOf(o.count),
                        String.valueOf(clientYearTotal.get(o.clientKey + SEP + o.year)),
                        emp == null ? "" : String.valueOf(emp[0]), co == null ? "" : co.size,
                        ci == null ? "" : String.join("; ", ci), consult, co == null ? "" : co.country,
                        o.salN > 0 ? String.format(Locale.ROOT, "%.0f", o.salSum / o.salN) : "", String.valueOf(o.salN)};
                line(w, (Object[]) f);
                mainRows++;
                if (consult.equals("Y")) { line(wc, (Object[]) f); consRows++; }
                if (emp != null) misc.inc("output rows with employee count");
                if (ci != null) misc.inc("output rows with company industries");
            }
        }
        log.info("  workforce_demand.csv                 : " + String.format("%,d", mainRows) + " rows (client x year x level x stack)");
        log.info("  workforce_demand_consultancies.csv   : " + String.format("%,d", consRows) + " rows (company industry contains 'consult')");

        // ---- client-year summary in the advisor's layout
        Path sumP = out.resolve("client_year_summary.csv");
        Map<String, List<OutRow>> byCY = new LinkedHashMap<>();
        for (OutRow o : rows) byCY.computeIfAbsent(o.clientKey + SEP + o.year, k -> new ArrayList<>()).add(o);
        try (BufferedWriter w = writer(sumP)) {
            line(w, "Client", "Client ID", "Yearly Revenue (USD)", "Year", "Resource Count", "Employee Count (latest snapshot)",
                    "Is Consultancy", "Level|Stack|Count breakdown");
            for (Map.Entry<String, List<OutRow>> e : byCY.entrySet()) {
                List<OutRow> l = new ArrayList<>(e.getValue());
                OutRow f0 = l.get(0);
                l.sort((a, b) -> b.count != a.count ? Long.compare(b.count, a.count) : (a.level + a.stack).compareTo(b.level + b.stack));
                StringBuilder bd = new StringBuilder();
                for (OutRow o : l) { if (bd.length() > 0) bd.append("; "); bd.append(o.level).append('|').append(o.stack).append('|').append(o.count); }
                String cid = f0.clientKey.startsWith("NAME::") ? "" : f0.clientKey;
                long[] emp = cid.isEmpty() ? null : employeeCounts.get(cid);
                line(w, f0.clientName, cid, REVENUE_NA, f0.year, String.valueOf(clientYearTotal.get(e.getKey())),
                        emp == null ? "" : String.valueOf(emp[0]), isConsultancy(cid.isEmpty() ? null : companyIndustries.get(cid)), bd.toString());
            }
        }
        log.info("  client_year_summary.csv              : " + String.format("%,d", byCY.size()) + " rows (client x year)");
        log.info("  postings_enriched.csv                : " + String.format("%,d", misc.get("postings kept")) + " rows (job-level trace of every decision)");
        log.info("  dropped_postings.csv                 : " + String.format("%,d", dropReasons.total()) + " rows");

        // ---- summaries for the report
        long totalCount = 0;
        for (OutRow o : rows) totalCount += o.count;
        log.section("STEP 4 - Result summary (main output = included postings)");
        log.info("  Total Resource Count (postings in output) : " + String.format("%,d", totalCount));
        log.info("  Distinct clients in output                : " + String.format("%,d", clientTotal.size()));
        log.info("  Output rows with employee-count match     : " + String.format("%,d", misc.get("output rows with employee count")) + " / " + mainRows);
        log.info("  Output rows with company-industry match   : " + String.format("%,d", misc.get("output rows with company industries")) + " / " + mainRows);
        log.info("");

        Counter lvl = new Counter(), stk = new Counter();
        Map<String, Counter> matrix = new TreeMap<>();
        for (OutRow o : rows) {
            lvl.add(o.level, o.count);
            stk.add(o.stack, o.count);
            matrix.computeIfAbsent(o.stack, k -> new Counter()).add(o.level, o.count);
        }
        log.info("  Resource Count by Designation Level");
        for (String L : LEVEL_ORDER) log.info(String.format("      %-12s %,9d", L, lvl.get(L)));
        log.info("");
        log.info("  Resource Count by Stack x Level");
        StringBuilder hdr = new StringBuilder(String.format("      %-16s", "Stack"));
        for (String L : LEVEL_ORDER) hdr.append(String.format("%11s", L));
        hdr.append(String.format("%11s", "TOTAL"));
        log.info(hdr.toString());
        for (Map.Entry<String, Long> e : stk.sortedByValueDesc()) {
            StringBuilder sb = new StringBuilder(String.format("      %-16s", e.getKey()));
            Counter c = matrix.get(e.getKey());
            for (String L : LEVEL_ORDER) sb.append(String.format("%,11d", c.get(L)));
            sb.append(String.format("%,11d", e.getValue()));
            log.info(sb.toString());
        }
        log.info("");
        log.info("  Top 15 clients by Resource Count (all industries)");
        topClients(clientTotal, false);
        log.info("  Top 15 consultancy clients by Resource Count");
        topClients(clientTotal, true);

        log.section("DATA LIMITATIONS - read before presenting");
        log.info("  1. Yearly Revenue is NOT in the Kaggle data -> column is 'NA'. Needs the organisation's client data or an external source.");
        log.info("  2. Resource Count = number of job postings (open demand), NOT employees deployed per client.");
        log.info("  3. Time coverage: years found = " + yearCounts.keySet() + ". A single snapshot year cannot support time-series forecasting or churn/survival analysis.");
        log.info("  4. Client = the EMPLOYER posting the job, not a consultancy's customer. 'Is Consultancy' flags employers whose industry contains 'consult'.");
        log.info("  5. Designation Level is derived: title keywords first (architect, manager/director, senior/lead/principal/staff, junior/intern),");
        log.info("     then LinkedIn experience level (Entry/Internship=Junior, Associate=Mid, Mid-Senior=Senior (lossy), Director/Executive=Management).");
        log.info("  6. Stack is derived from title regex rules; generic titles (e.g. 'Software Engineer') are resolved by counting FE vs BE keywords");
        log.info("     in the description; otherwise 'Software-Other'. See stack_source / stack_rule columns in postings_enriched.csv.");
        log.info("  7. Company Size Code is LinkedIn's ordinal band code from companies.csv (not a headcount).");
        log.info("  8. Employee Count is only available for the companies in employee_counts.csv (latest snapshot kept).");
    }

    private void topClients(Map<String, Long> clientTotal, boolean consultOnly) {
        List<Map.Entry<String, Long>> l = new ArrayList<>(clientTotal.entrySet());
        l.sort((a, b) -> Long.compare(b.getValue(), a.getValue()));
        int shown = 0;
        for (Map.Entry<String, Long> e : l) {
            if (shown >= 15) break;
            String cid = e.getKey().startsWith("NAME::") ? "" : e.getKey();
            String c = isConsultancy(cid.isEmpty() ? null : companyIndustries.get(cid));
            if (consultOnly && !c.equals("Y")) continue;
            log.info(String.format("      %,7d  %s%s", e.getValue(), clientNames.getOrDefault(e.getKey(), e.getKey()), c.equals("Y") ? "  [consultancy]" : ""));
            shown++;
        }
    }

    private static int levelRank(String l) {
        for (int i = 0; i < LEVEL_ORDER.length; i++) if (LEVEL_ORDER[i].equals(l)) return i;
        return LEVEL_ORDER.length;
    }

    // ====================================================================================== classification
    static final class Classifier {
        static final class Cls {
            final String stack, source, rule;
            Cls(String stack, String source, String rule) { this.stack = stack; this.source = source; this.rule = rule; }
        }

        private static final class Rule {
            final String stack, label;
            final Pattern p;
            Rule(String stack, String regex) {
                this.stack = stack;
                this.p = Pattern.compile(regex, Pattern.CASE_INSENSITIVE);
                this.label = stack + " <- " + regex;
            }
        }

        // Ordered: first match wins. Order matters (e.g. DevOps/QA before generic engineer, Mobile before FE, FullStack before FE/BE).
        private static final Rule[] RULES = {
                new Rule("QA", "\\b(qa|sdet|quality assurance (engineer|analyst|tester|automation)|test automation|software (test|quality)|test engineer|tester|automation test|qe engineer|engineer in test)\\b"),
                new Rule("DevOps", "\\b(devops|devsecops|sre|site reliability|platform engineer|cloud (engineer|architect|developer|operations)|infrastructure engineer|release engineer|build engineer|kubernetes|aws engineer|azure engineer|mlops)\\b"),
                new Rule("Security", "\\b(cyber ?security|information security|infosec|security (engineer|architect)|security analyst|penetration test|pentest|appsec|soc analyst)\\b"),
                new Rule("Data-Eng", "\\b(data engineer|etl|big data|data warehouse|dba|database (administrator|engineer|developer)|snowflake|databricks|data architect|analytics engineer)\\b"),
                new Rule("Data-AI", "\\b(data scien\\w*|machine learning|ml engineer|ml|ai engineer|artificial intelligence|deep learning|nlp|computer vision|data analyst|business intelligence|bi (developer|analyst|engineer)|analytics (engineer|consultant|developer)|llm|generative ai)\\b"),
                new Rule("ERP-CRM", "\\b(sap|salesforce|servicenow|workday|netsuite|dynamics 365|ms dynamics|oracle (ebs|fusion|erp|hcm|apps|cloud)|peoplesoft|erp|crm (developer|consultant|analyst|administrator)|power platform|power apps|sharepoint)\\b"),
                new Rule("Mobile", "\\b(ios|android|mobile (developer|engineer|app)|flutter|react native|swift (developer|engineer)|kotlin|xamarin)\\b"),
                new Rule("FullStack", "\\b(full[ -]?stack|web developer|web engineer)\\b"),
                new Rule("FE", "\\b(front[ -]?end|ui (developer|engineer)|ux engineer|react(js)?( developer| engineer)?|angular|vue(js)?|javascript developer|typescript developer)\\b"),
                new Rule("BE", "\\b(back[ -]?end|java (developer|engineer)|python (developer|engineer)|node(\\.?js)? (developer|engineer)|golang|go (developer|engineer)|php developer|ruby( on rails)?|rails developer|c\\+\\+ (developer|engineer)|scala|spring boot|api (developer|engineer)|microservices)\\b|\\.net\\b|\\bdotnet\\b|c#"),
                new Rule("Software-Other", "\\b((software|application|applications|systems?|firmware|embedded) (engineer|developer|architect|development)|programmer|sde|swe)\\b"),
                new Rule("IT-Ops", "\\b(it (support|manager|specialist|technician|administrator|analyst|director)|help ?desk|systems? administrator|sysadmin|network (engineer|administrator|technician|architect)|desktop support|technical support (engineer|specialist)|service desk|infrastructure (analyst|administrator))\\b"),
                new Rule("?GATE", "\\b(developer|engineer|programmer|architect)\\b"),
        };

        private static Pattern kw(String s) {
            return Pattern.compile("(?<![a-z0-9])" + Pattern.quote(s) + "(?![a-z0-9])");
        }

        private static final Pattern[] FE_KW = mk("react", "angular", "vue", "javascript", "typescript", "html", "css", "jquery", "redux", "next.js", "webpack");
        private static final Pattern[] BE_KW = mk("java", "spring", "python", "node.js", "c#", ".net", "golang", "ruby", "php", "sql", "mysql", "postgresql",
                "rest api", "microservices", "django", "flask", "kafka", "mongodb");
        private static final Pattern[] GEN_KW = mk("aws", "azure", "gcp", "docker", "kubernetes", "git", "ci/cd", "software development", "sdlc", "unit test", "c++");

        private static Pattern[] mk(String... s) {
            Pattern[] p = new Pattern[s.length];
            for (int i = 0; i < s.length; i++) p[i] = kw(s[i]);
            return p;
        }

        private static int hits(Pattern[] ps, String text) {
            int n = 0;
            for (Pattern p : ps) if (p.matcher(text).find()) n++;
            return n;
        }

        static Cls stack(String title, String description) {
            for (Rule r : RULES) {
                if (!r.p.matcher(title).find()) continue;
                if (r.stack.equals("Software-Other")) return refine(description, "title+description", r.label, "title");
                if (r.stack.equals("?GATE")) {
                    String d = description.toLowerCase(Locale.ROOT);
                    int tech = hits(FE_KW, d) + hits(BE_KW, d) + hits(GEN_KW, d);
                    if (tech >= 3) return refine(description, "title+description(gate>=3 tech keywords)", r.label, "title+description(gate>=3 tech keywords)");
                    return new Cls(NON_TECH, "title(generic engineer/developer, <3 tech keywords in description)", null);
                }
                return new Cls(r.stack, "title", r.label);
            }
            return new Cls(NON_TECH, "no title rule matched", null);
        }

        // Resolve a generic software role into FE / BE by counting distinct keywords in the description.
        private static Cls refine(String description, String srcResolved, String rule, String srcUnresolved) {
            String d = description.toLowerCase(Locale.ROOT);
            int fe = hits(FE_KW, d), be = hits(BE_KW, d);
            if (Math.max(fe, be) >= 2 && fe != be) return new Cls(fe > be ? "FE" : "BE", srcResolved, rule);
            return new Cls("Software-Other", srcUnresolved, rule);
        }

        private static final Pattern ARCH = Pattern.compile("\\barchitect\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern MGMT = Pattern.compile("\\b(manager|director|head of|vp|vice president|chief|cto|cio|president)\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern SENIOR = Pattern.compile("\\b(senior|sr|lead|principal|staff)\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern JUNIOR = Pattern.compile("\\b(junior|jr|intern|internship|graduate|entry[ -]level|trainee|apprentice)\\b", Pattern.CASE_INSENSITIVE);

        /** returns {level, source} */
        static String[] level(String title, String exp) {
            if (ARCH.matcher(title).find()) return new String[]{"Architect", "title keyword"};
            if (MGMT.matcher(title).find()) return new String[]{"Management", "title keyword"};
            if (SENIOR.matcher(title).find()) return new String[]{"Senior", "title keyword"};
            if (JUNIOR.matcher(title).find()) return new String[]{"Junior", "title keyword"};
            switch (exp) {
                case "Internship":
                case "Entry level": return new String[]{"Junior", "experience_level"};
                case "Associate": return new String[]{"Mid", "experience_level"};
                case "Mid-Senior level": return new String[]{"Senior", "experience_level (Mid-Senior mapped to Senior, lossy)"};
                case "Director":
                case "Executive": return new String[]{"Management", "experience_level"};
                default: return new String[]{"Unspecified", "no title keyword and no experience_level"};
            }
        }
    }

    // ====================================================================================== small data classes
    static final class Company { String id, name, size, country; }

    static final class Agg { long count; double salSum; long salN; }

    static final class OutRow { String clientKey, clientName, year, level, stack; long count; double salSum; long salN; }

    static final class Counter extends TreeMap<String, Long> {
        long inc(String k) { return merge(k, 1L, Long::sum); }
        void add(String k, long n) { merge(k, n, Long::sum); }
        long get(String k) { Long v = super.get(k); return v == null ? 0 : v; }
        long total() { long t = 0; for (long v : values()) t += v; return t; }
        List<Map.Entry<String, Long>> sortedByValueDesc() {
            List<Map.Entry<String, Long>> l = new ArrayList<>(entrySet());
            l.sort((a, b) -> Long.compare(b.getValue(), a.getValue()));
            return l;
        }
    }

    // ====================================================================================== helpers
    static String normId(String s) {
        s = s.trim();
        return s.endsWith(".0") ? s.substring(0, s.length() - 2) : s;
    }

    static long parseLong(String s) {
        try { return (long) Double.parseDouble(s.trim()); } catch (Exception e) { return 0; }
    }

    static Integer yearOf(String ts) {
        if (ts == null || ts.trim().isEmpty()) return null;
        try {
            double d = Double.parseDouble(ts.trim());
            long ms = d < 1e11 ? (long) (d * 1000) : (long) d; // seconds vs milliseconds
            int y = Instant.ofEpochMilli(ms).atZone(ZoneOffset.UTC).getYear();
            return (y >= 2000 && y <= 2100) ? y : null;
        } catch (Exception e) {
            return null;
        }
    }

    static BufferedWriter writer(Path p) throws IOException {
        return new BufferedWriter(new OutputStreamWriter(Files.newOutputStream(p), StandardCharsets.UTF_8), 1 << 16);
    }

    static String esc(String s) {
        if (s == null) return "";
        if (s.indexOf(',') >= 0 || s.indexOf('"') >= 0 || s.indexOf('\n') >= 0 || s.indexOf('\r') >= 0) {
            return '"' + s.replace("\"", "\"\"") + '"';
        }
        return s;
    }

    static void line(Writer w, Object... f) throws IOException {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < f.length; i++) {
            if (i > 0) sb.append(',');
            sb.append(esc(f[i] == null ? "" : f[i].toString()));
        }
        sb.append('\n');
        w.write(sb.toString());
    }

    private void logRead(String name, ReadStats s, String note) {
        log.info("  " + name);
        log.info("      columns (" + s.columns + "): " + s.header);
        log.info("      data rows read: " + String.format("%,d", s.rows) + ", malformed (wrong column count) skipped: " + s.malformed
                + (note.isEmpty() ? "" : "  | " + note));
        for (String m : s.malformedSamples) log.warn("      malformed sample: " + m);
    }

    // ====================================================================================== CSV reading
    interface RowHandler { void accept(Row r) throws IOException; }

    static final class Row {
        final String[] v;
        final Map<String, Integer> idx;
        Row(String[] v, Map<String, Integer> idx) { this.v = v; this.idx = idx; }
        String get(String col) { Integer i = idx.get(col); return (i == null || i >= v.length) ? "" : v[i]; }
        String t(String col) { return get(col).trim(); }
    }

    static final class ReadStats {
        long rows, malformed;
        int columns;
        String header = "";
        final List<String> malformedSamples = new ArrayList<>();
    }

    static ReadStats readCsv(Path path, String[] required, RowHandler h) throws IOException {
        ReadStats st = new ReadStats();
        try (CsvReader rd = new CsvReader(path)) {
            String[] header = rd.readRecord();
            if (header == null) throw new IOException("Empty file: " + path);
            header[0] = header[0].replace("﻿", "");
            Map<String, Integer> idx = new HashMap<>();
            for (int i = 0; i < header.length; i++) idx.put(header[i].trim(), i);
            for (String c : required) if (!idx.containsKey(c)) throw new IOException("Column '" + c + "' missing in " + path);
            st.columns = header.length;
            st.header = String.join(",", header);
            String[] rec;
            while ((rec = rd.readRecord()) != null) {
                if (rec.length == 1 && rec[0].isEmpty()) continue; // blank line
                st.rows++;
                if (rec.length != header.length) {
                    st.malformed++;
                    if (st.malformedSamples.size() < 5) {
                        String s = String.join(",", rec);
                        st.malformedSamples.add("fields=" + rec.length + " expected=" + header.length + " : " + (s.length() > 120 ? s.substring(0, 120) + "..." : s));
                    }
                    continue;
                }
                h.accept(new Row(rec, idx));
            }
        }
        return st;
    }

    /** RFC-4180 reader: quoted fields, escaped quotes (""), embedded commas and newlines, CRLF. */
    static final class CsvReader implements Closeable {
        private final Reader in;
        private final char[] buf = new char[1 << 16];
        private int pos = 0, lim = 0;

        CsvReader(Path p) throws IOException {
            in = new InputStreamReader(Files.newInputStream(p), StandardCharsets.UTF_8);
        }

        private int read() throws IOException {
            if (pos >= lim) {
                lim = in.read(buf, 0, buf.length);
                pos = 0;
                if (lim <= 0) { lim = 0; return -1; }
            }
            return buf[pos++];
        }

        String[] readRecord() throws IOException {
            List<String> fields = new ArrayList<>();
            StringBuilder sb = new StringBuilder();
            boolean inQuotes = false, any = false;
            int c;
            while ((c = read()) != -1) {
                any = true;
                if (inQuotes) {
                    if (c == '"') {
                        int n = read();
                        if (n == '"') sb.append('"');
                        else { inQuotes = false; if (n != -1) pos--; }
                    } else sb.append((char) c);
                } else if (c == '"' && sb.length() == 0) {
                    inQuotes = true;
                } else if (c == ',') {
                    fields.add(sb.toString());
                    sb.setLength(0);
                } else if (c == '\n') {
                    fields.add(sb.toString());
                    return fields.toArray(new String[0]);
                } else if (c != '\r') {
                    sb.append((char) c);
                }
            }
            if (!any) return null;
            fields.add(sb.toString());
            return fields.toArray(new String[0]);
        }

        @Override
        public void close() throws IOException { in.close(); }
    }

    // ====================================================================================== audit log
    static final class AuditLog implements Closeable {
        private final PrintWriter w;
        private final long t0 = System.currentTimeMillis();

        AuditLog(Path p) throws IOException {
            w = new PrintWriter(new OutputStreamWriter(Files.newOutputStream(p), StandardCharsets.UTF_8), true);
        }

        private String ts() { return String.format("[+%6.1fs] ", (System.currentTimeMillis() - t0) / 1000.0); }

        void title(String s) { raw("=".repeat(100)); raw(s); raw("=".repeat(100)); }

        void section(String s) { raw(""); raw("-".repeat(100)); raw(ts() + s); raw("-".repeat(100)); }

        void info(String s) { raw(s); }

        void warn(String s) { raw("WARNING " + s); }

        void progress(String s) { System.out.println(ts() + s); }

        private void raw(String s) { System.out.println(s); w.println(s); }

        @Override
        public void close() { w.close(); }
    }
}
