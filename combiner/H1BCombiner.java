import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;
import javax.xml.stream.XMLInputFactory;
import javax.xml.stream.XMLStreamConstants;
import javax.xml.stream.XMLStreamException;
import javax.xml.stream.XMLStreamReader;

/**
 * H1BCombiner - turns the US Department of Labor (OFLC) LCA / H-1B disclosure files into the project's target schema:
 *
 *   Client | Yearly Revenue | Year | Designation Level | Stack | Resource Count
 *
 * plus a MONTHLY series (for time-series forecasting). Client = the employer that filed the LCA (for staffing /
 * consulting firms this is the consultancy itself). Resource Count = certified H-1B worker positions requested.
 *
 * Run (Java 11+, no libraries; reads .xlsx and .csv natively):
 *   java H1BCombiner.java <folderOrFile> <outputDir> [options]
 *
 * Options:
 *   --include-non-tech      keep non-technology roles in the main outputs (default: technology roles only)
 *   --date=decision|received  which date defines Year / Month (default decision)
 *   --year=fiscal|calendar    Year column = US fiscal year Oct-Sep (default; FY2024 = Oct 2023 - Sep 2024) or calendar year
 *   --revenue=file.csv      optional revenue lookup (Client,Year,Revenue) to fill "Yearly Revenue (USD)"
 *   --all-visa-classes      also include H-1B1 and E-3 (default: H-1B only)
 *   --trace                 also write lca_trace.csv, one row per kept record (large)
 *   --max-rows=N            read at most N data rows per file (quick test)
 *
 * Every step is recorded in <outputDir>/combine_report.txt so the process can be shown to an advisor.
 */
public class H1BCombiner {

    // ====================================================================================== CLI
    public static void main(String[] args) throws Exception {
        // Large DOL sheets contain cells over the JDK default XML entity limit (100,000 chars).
        // Lift the limits before any XML parser is created, so no -D flags are needed on the command line.
        System.setProperty("jdk.xml.maxGeneralEntitySizeLimit", "0");
        System.setProperty("jdk.xml.totalEntitySizeLimit", "0");
        System.setProperty("jdk.xml.entityExpansionLimit", "0");
        List<String> pos = new ArrayList<>();
        Map<String, String> opt = new HashMap<>();
        for (String a : args) {
            if (a.startsWith("--")) {
                int e = a.indexOf('=');
                if (e > 0) opt.put(a.substring(2, e), a.substring(e + 1));
                else opt.put(a.substring(2), "true");
            } else pos.add(a);
        }
        if (pos.size() < 2) {
            System.err.println("Usage: java H1BCombiner.java <folderOrFile> <outputDir> [--include-non-tech] [--date=decision|received] "
                    + "[--revenue=file.csv] [--all-visa-classes] [--trace] [--max-rows=N]");
            System.exit(1);
        }
        new H1BCombiner(Paths.get(pos.get(0)), Paths.get(pos.get(1)), opt).run();
    }

    // ====================================================================================== constants
    static final String SEP = "\u0001";
    static final String NA = "NA";
    static final String NON_TECH = "Non-Tech";
    static final String[] LEVEL_ORDER = {"Architect", "Senior", "Mid", "Junior", "Management", "Unspecified"};

    /** logical field -> accepted header names (normalised: upper case, spaces as underscores). Order = priority. */
    static final String[][] FIELDS = {
            {"case_number", "CASE_NUMBER", "CASE_NO"},
            {"case_status", "CASE_STATUS", "STATUS"},
            {"received_date", "RECEIVED_DATE", "CASE_RECEIVED_DATE", "CASE_SUBMITTED"},
            {"decision_date", "DECISION_DATE", "CASE_DECISION_DATE"},
            {"visa_class", "VISA_CLASS"},
            {"job_title", "JOB_TITLE", "LCA_CASE_JOB_TITLE"},
            {"soc_code", "SOC_CODE", "LCA_CASE_SOC_CODE"},
            {"soc_title", "SOC_TITLE", "SOC_NAME", "LCA_CASE_SOC_NAME"},
            {"workers", "TOTAL_WORKER_POSITIONS", "TOTAL_WORKERS"},
            {"new_emp", "NEW_EMPLOYMENT"},
            {"cont_emp", "CONTINUED_EMPLOYMENT"},
            {"employer", "EMPLOYER_NAME", "LCA_CASE_EMPLOYER_NAME", "EMPLOYER_BUSINESS_NAME"},
            {"naics", "NAICS_CODE", "LCA_CASE_NAICS_CODE"},
            {"dependent", "H_1B_DEPENDENT", "H-1B_DEPENDENT", "H1B_DEPENDENT"},
            {"wage_from", "WAGE_RATE_OF_PAY_FROM", "LCA_CASE_WAGE_RATE_FROM", "WAGE_RATE_OF_PAY_FROM_1"},
            {"wage_to", "WAGE_RATE_OF_PAY_TO", "LCA_CASE_WAGE_RATE_TO", "WAGE_RATE_OF_PAY_TO_1"},
            {"wage_unit", "WAGE_UNIT_OF_PAY", "LCA_CASE_WAGE_RATE_UNIT", "WAGE_UNIT_OF_PAY_1"},
            {"pw_level", "PW_WAGE_LEVEL", "PW_WAGE_LEVEL_1"},
    };
    static final String[] REQUIRED = {"case_number", "case_status", "job_title", "employer"};

    // ====================================================================================== state
    private final Path inPath, out;
    private final boolean includeNonTech, allVisa, trace, dateReceived, fiscalYear;
    private final long maxRows;
    private final Path revenuePath;
    private AuditLog log;

    private final LongSet seenCases = new LongSet(1 << 20);
    private final Map<String, Agg> aggs = new HashMap<>();
    private final Map<String, Emp> emps = new HashMap<>();
    private final Map<String, Double> revenue = new HashMap<>();
    private final Map<String, TitleAud> titleAudit = new HashMap<>();
    private final List<String[]> sample = new ArrayList<>();
    private long sampleSeen = 0;
    private final Random rnd = new Random(42);

    private final Counter dropReasons = new Counter();
    private final Counter statusCounts = new Counter();
    private final Counter visaCounts = new Counter();
    private final Counter levelSrc = new Counter();
    private final Counter stackSrc = new Counter();
    private final Counter ruleHits = new Counter();
    private final Counter allStack = new Counter();
    private final Counter misc = new Counter();
    private final List<String> dateSamples = new ArrayList<>();
    private final List<String> failedFiles = new ArrayList<>();
    private final Map<Integer, TreeSet<String>> coverage = new TreeMap<>(); // fiscal year (Oct-Sep) -> months with certified H-1B records
    private BufferedWriter traceW;

    H1BCombiner(Path in, Path out, Map<String, String> o) {
        this.inPath = in;
        this.out = out;
        this.includeNonTech = o.containsKey("include-non-tech");
        this.allVisa = o.containsKey("all-visa-classes");
        this.trace = o.containsKey("trace");
        this.dateReceived = "received".equalsIgnoreCase(o.get("date"));
        this.fiscalYear = !"calendar".equalsIgnoreCase(o.get("year")); // default: US federal fiscal year (Oct-Sep), the basis of the DOL files
        this.maxRows = o.containsKey("max-rows") ? Long.parseLong(o.get("max-rows")) : Long.MAX_VALUE;
        this.revenuePath = o.containsKey("revenue") ? Paths.get(o.get("revenue")) : null;
    }

    // ====================================================================================== main flow
    void run() throws IOException {
        Files.createDirectories(out);
        log = new AuditLog(out.resolve("combine_report.txt"));
        try {
            log.title("H-1B (DOL LCA) - DATA COMBINATION REPORT");
            log.info("Run started      : " + java.time.Instant.now());
            log.info("Java             : " + System.getProperty("java.version"));
            log.info("Input            : " + inPath.toAbsolutePath());
            log.info("Output folder    : " + out.toAbsolutePath());
            log.info("Options          : include-non-tech=" + includeNonTech + ", date-basis=" + (dateReceived ? "received" : "decision")
                    + ", year-basis=" + (fiscalYear ? "fiscal (Oct-Sep)" : "calendar") + ", all-visa-classes=" + allVisa + ", trace=" + trace + ", revenue-file=" + (revenuePath == null ? "none" : revenuePath));
            loadRevenue();
            List<Path> files = findFiles();
            if (trace) {
                traceW = writer(out.resolve("lca_trace.csv"));
                line(traceW, "case_number", "employer", "job_title", "soc_code", "pw_level", "date", "positions", "level", "level_source",
                        "stack", "stack_source", "stack_rule", "annual_wage_usd", "included_in_output");
            }
            log.section("STEP 2 - Read files (newest first; each quarterly file holds only its own quarter, duplicates removed by CASE_NUMBER)");
            int used = 0;
            for (Path f : files) {
                try { if (processFile(f)) used++; }
                catch (Exception ex) { // unreadable / truncated download: skip it loudly instead of aborting the whole run
                    failedFiles.add(f.getFileName() + "  (" + ex.getClass().getSimpleName() + ": " + ex.getMessage() + ")");
                    log.warn("FILE SKIPPED - could not be read, probably an incomplete download: " + f.getFileName() + " -> " + ex);
                }
            }
            if (traceW != null) traceW.close();
            if (used == 0) throw new IOException("No usable LCA file found - see the warnings above (header names are listed).");
            writeOutputs();
            log.info("");
            log.info("DONE. Report: " + out.resolve("combine_report.txt").toAbsolutePath());
        } finally {
            log.close();
        }
    }

    // ---------------------------------------------------------------------------------- step 0/1
    private void loadRevenue() throws IOException {
        if (revenuePath == null) return;
        log.section("STEP 0 - Load revenue lookup");
        long rows = 0, bad = 0;
        try (CsvReader rd = new CsvReader(revenuePath)) {
            String[] h = rd.next();
            if (h == null) throw new IOException("Empty revenue file");
            int ic = -1, iy = -1, ir = -1;
            for (int i = 0; i < h.length; i++) {
                String n = h[i].toLowerCase(Locale.ROOT);
                if (ic < 0 && (n.contains("client") || n.contains("company") || n.equals("name") || n.contains("employer"))) ic = i;
                else if (iy < 0 && n.contains("year")) iy = i;
                else if (ir < 0 && n.contains("revenue")) ir = i;
            }
            if (ic < 0 || iy < 0 || ir < 0) throw new IOException("Revenue file needs columns for client, year and revenue; found: " + String.join(",", h));
            String[] r;
            while ((r = rd.next()) != null) {
                if (r.length <= Math.max(ic, Math.max(iy, ir))) continue;
                rows++;
                Double v = parseMoney(r[ir]);
                String y = r[iy].trim().replaceAll("\\.0+$", "");
                if (v == null || !y.matches("\\d{4}") || r[ic].trim().isEmpty()) { bad++; continue; }
                revenue.put(normName(r[ic]) + SEP + y, v);
            }
        }
        log.info("  revenue rows read: " + rows + ", usable: " + revenue.size() + ", unusable (blank/invalid): " + bad);
    }

    private List<Path> findFiles() throws IOException {
        log.section("STEP 1 - Input files");
        List<Path> files = new ArrayList<>();
        if (Files.isRegularFile(inPath)) files.add(inPath);
        else if (Files.isDirectory(inPath)) {
            try (DirectoryStream<Path> ds = Files.newDirectoryStream(inPath)) {
                for (Path p : ds) {
                    String n = p.getFileName().toString().toLowerCase(Locale.ROOT);
                    if (!Files.isRegularFile(p) || n.startsWith(".") || n.startsWith("~$")) continue;
                    if (n.endsWith(".xlsx") || n.endsWith(".csv")) files.add(p);
                    else if (n.endsWith(".xls")) log.warn("  skipped legacy .xls (open in Excel/LibreOffice and save as .xlsx or .csv): " + p.getFileName());
                }
            }
        } else throw new IOException("Input not found: " + inPath);
        files.sort((a, b) -> b.getFileName().toString().compareToIgnoreCase(a.getFileName().toString()));
        for (Path f : files) log.info(String.format("  %-60s %,15d bytes", f.getFileName(), Files.size(f)));
        if (files.isEmpty()) throw new IOException("No .xlsx/.csv files in " + inPath);
        return files;
    }

    // ---------------------------------------------------------------------------------- per file
    private boolean processFile(Path p) throws IOException {
        String fname = p.getFileName().toString();
        log.info("");
        log.info("  FILE " + fname);
        Matcher fy = Pattern.compile("FY ?_?(20\\d{2})", Pattern.CASE_INSENSITIVE).matcher(fname);
        if (fy.find()) log.info("      fiscal year in file name: " + fy.group(1));
        RecordSource src = fname.toLowerCase(Locale.ROOT).endsWith(".xlsx") ? new XlsxReader(p) : new CsvReader(p);
        try {
            String[] header = src.next();
            if (header == null) { log.warn("      empty file, skipped"); return false; }
            Map<String, Integer> idx = new HashMap<>();
            for (int i = 0; i < header.length; i++) idx.putIfAbsent(norm(header[i]), i);
            Map<String, Integer> col = new HashMap<>();
            StringBuilder mapped = new StringBuilder();
            for (String[] f : FIELDS) {
                for (int k = 1; k < f.length; k++) {
                    Integer ix = idx.get(f[k]);
                    if (ix != null) { col.put(f[0], ix); mapped.append(f[0]).append("<-").append(f[k]).append("  "); break; }
                }
            }
            log.info("      columns in file: " + header.length);
            log.info("      mapped fields : " + mapped);
            List<String> missing = new ArrayList<>();
            for (String r : REQUIRED) if (!col.containsKey(r)) missing.add(r);
            if (!col.containsKey("decision_date") && !col.containsKey("received_date")) missing.add("decision_date|received_date");
            if (!missing.isEmpty()) {
                log.warn("      SKIPPED - required fields not found: " + missing + " (this is normal for DOL 'Appendix A' / 'Worksite' files)");
                StringBuilder hs = new StringBuilder();
                for (int i = 0; i < Math.min(header.length, 60); i++) hs.append(header[i]).append(", ");
                log.warn("      header (first 60): " + hs);
                return false;
            }
            for (String f : new String[]{"workers", "new_emp", "cont_emp", "soc_code", "pw_level", "naics", "dependent", "wage_from", "wage_unit", "visa_class"}) {
                if (!col.containsKey(f)) log.warn("      optional field missing: " + f + " (handled with defaults, see limitations)");
            }
            boolean[] want = new boolean[header.length];
            for (int ix : col.values()) want[ix] = true;
            src.setWanted(want);

            Counter before = new Counter();
            before.putAll(dropReasons);
            long rows = 0, kept0 = misc.get("records kept"), emptyBefore = misc.get("empty formatted rows ignored");
            String[] rec;
            while ((rec = src.next()) != null) {
                rows++;
                if (rows > maxRows) break;
                if (rows % 100000 == 0) log.progress("      ... " + String.format("%,d", rows) + " rows");
                handle(rec, col);
            }
            log.info("      sheet rows read : " + String.format("%,d", rows) + "  (of which empty formatting-only rows ignored: "
                    + String.format("%,d", misc.get("empty formatted rows ignored") - emptyBefore) + ")");
            log.info("      certified records kept (before tech filter): " + String.format("%,d", misc.get("records kept") - kept0));
            for (Map.Entry<String, Long> e : dropReasons.entrySet()) {
                long d = e.getValue() - before.get(e.getKey());
                if (d > 0) log.info("      dropped - " + e.getKey() + ": " + String.format("%,d", d));
            }
            return true;
        } finally {
            src.close();
        }
    }

    private static String g(String[] r, Map<String, Integer> col, String f) {
        Integer i = col.get(f);
        return (i == null || i >= r.length || r[i] == null) ? "" : r[i].trim();
    }

    private void handle(String[] r, Map<String, Integer> col) throws IOException {
        String caseNo = g(r, col, "case_number");
        if (caseNo.isEmpty() && g(r, col, "employer").isEmpty() && g(r, col, "job_title").isEmpty() && g(r, col, "case_status").isEmpty()) {
            misc.inc("empty formatted rows ignored"); // DOL xlsx files carry many blank rows that only hold cell formatting
            return;
        }
        misc.inc("rows seen");
        if (caseNo.isEmpty()) { dropReasons.inc("missing case_number"); return; }
        if (!seenCases.add(hash64(caseNo))) { dropReasons.inc("duplicate case_number (already read from a newer/other file)"); return; }

        String status = g(r, col, "case_status").toUpperCase(Locale.ROOT);
        statusCounts.inc(status.isEmpty() ? "(blank)" : status);
        if (!status.equals("CERTIFIED")) { dropReasons.inc("case_status not CERTIFIED (" + (status.isEmpty() ? "blank" : status) + ")"); return; }

        String visa = g(r, col, "visa_class").toUpperCase(Locale.ROOT);
        visaCounts.inc(visa.isEmpty() ? "(blank)" : visa);
        if (!allVisa && !visa.isEmpty() && !visa.equals("H-1B")) { dropReasons.inc("visa_class " + visa + " (not H-1B)"); return; }

        String dDec = g(r, col, "decision_date"), dRec = g(r, col, "received_date");
        LocalDate d = parseDate(dateReceived ? dRec : dDec);
        if (d == null) { d = parseDate(dateReceived ? dDec : dRec); if (d != null) misc.inc("date fell back to the other date column"); }
        if (d == null) {
            dropReasons.inc("no parsable date");
            if (dateSamples.size() < 5) dateSamples.add("decision='" + dDec + "' received='" + dRec + "'");
            return;
        }
        coverage.computeIfAbsent(d.getMonthValue() >= 10 ? d.getYear() + 1 : d.getYear(), k -> new TreeSet<>())
                .add(String.format("%04d-%02d", d.getYear(), d.getMonthValue()));
        String empRaw = g(r, col, "employer");
        String key = normName(empRaw);
        if (key.isEmpty()) { dropReasons.inc("missing employer name"); return; }

        String title = g(r, col, "job_title");
        String soc = socOf(g(r, col, "soc_code"));
        String pw = g(r, col, "pw_level").toUpperCase(Locale.ROOT).replace("LEVEL", "").trim();

        long workers = parseLongSafe(g(r, col, "workers"), -1);
        if (workers <= 0) { workers = 1; misc.inc("worker positions blank/0 -> counted as 1"); }
        long newE = Math.max(0, parseLongSafe(g(r, col, "new_emp"), 0));
        long contE = Math.max(0, parseLongSafe(g(r, col, "cont_emp"), 0));

        Double wage = annualWage(g(r, col, "wage_from"), g(r, col, "wage_to"), g(r, col, "wage_unit"));

        String[] lv = Classifier.level(title, pw);
        Classifier.Cls st = Classifier.stack(title, soc);
        levelSrc.inc(lv[1]);
        stackSrc.inc(st.source);
        allStack.add(st.stack, workers);
        if (st.rule != null) ruleHits.inc(st.rule);
        misc.inc("records kept");

        boolean included = includeNonTech || !st.stack.equals(NON_TECH);
        audit(title, soc, st, workers);
        sampleRow(caseNo, empRaw, title, soc, pw, d, workers, lv, st, wage, included);
        if (traceW != null) {
            line(traceW, caseNo, empRaw, title, soc, pw, d.toString(), String.valueOf(workers), lv[0], lv[1], st.stack, st.source,
                    st.rule == null ? "" : st.rule, wage == null ? "" : String.format(Locale.ROOT, "%.0f", wage), included ? "Y" : "N");
        }
        if (!included) { misc.inc("excluded non-tech records"); misc.add("excluded non-tech positions", workers); return; }

        String ym = String.format("%04d-%02d", d.getYear(), d.getMonthValue());
        Agg a = aggs.computeIfAbsent(key + SEP + ym + SEP + lv[0] + SEP + st.stack, k -> new Agg());
        a.positions += workers; a.filings++; a.newPos += newE; a.contPos += contE;
        if (wage != null) { a.wageSum += wage * workers; a.wagePos += workers; }

        Emp e = emps.computeIfAbsent(key, k -> new Emp());
        e.names.merge(empRaw, 1, Integer::sum);
        String nx = g(r, col, "naics").replaceAll("[^0-9]", "");
        if (!nx.isEmpty()) e.naics.merge(nx.length() > 6 ? nx.substring(0, 6) : nx, 1, Integer::sum);
        if (g(r, col, "dependent").toUpperCase(Locale.ROOT).startsWith("Y")) e.dependent = true;
        e.positions += workers;
    }

    private void audit(String title, String soc, Classifier.Cls st, long workers) {
        String k = title.toLowerCase(Locale.ROOT).replaceAll("\\s+", " ").trim() + SEP + soc;
        TitleAud t = titleAudit.get(k);
        if (t == null) {
            if (titleAudit.size() >= 400000) { misc.inc("title audit cap reached (new titles not tracked)"); return; }
            t = new TitleAud(); t.stack = st.stack; t.source = st.source; t.rule = st.rule == null ? "" : st.rule;
            titleAudit.put(k, t);
        }
        t.records++; t.positions += workers;
    }

    private void sampleRow(String caseNo, String emp, String title, String soc, String pw, LocalDate d, long workers, String[] lv,
                           Classifier.Cls st, Double wage, boolean included) {
        sampleSeen++;
        String[] row = {caseNo, emp, title, soc, pw, d.toString(), String.valueOf(workers), lv[0], lv[1], st.stack, st.source,
                st.rule == null ? "" : st.rule, wage == null ? "" : String.format(Locale.ROOT, "%.0f", wage), included ? "Y" : "N"};
        if (sample.size() < 3000) sample.add(row);
        else {
            long j = (long) (rnd.nextDouble() * sampleSeen);
            if (j < 3000) sample.set((int) j, row);
        }
    }

    // ---------------------------------------------------------------------------------- step 3
    private void writeOutputs() throws IOException {
        log.section("STEP 3 - Records, filters and classification summary");
        log.info("  Rows with data (all files)              : " + String.format("%,d", misc.get("rows seen")));
        log.info("  Empty formatting-only rows ignored      : " + String.format("%,d", misc.get("empty formatted rows ignored")));
        log.info("  Certified H-1B records kept             : " + String.format("%,d", misc.get("records kept")));
        log.info("  Dropped records                         : " + String.format("%,d", dropReasons.total()));
        for (Map.Entry<String, Long> e : dropReasons.sortedByValueDesc()) log.info("      dropped - " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        log.info("  CASE_STATUS values seen (after de-duplication):");
        for (Map.Entry<String, Long> e : statusCounts.sortedByValueDesc()) log.info("      " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        log.info("  VISA_CLASS values seen among certified records:");
        for (Map.Entry<String, Long> e : visaCounts.sortedByValueDesc()) log.info("      " + e.getKey() + ": " + String.format("%,d", e.getValue()));
        for (String m : misc.keySet()) {
            if (m.startsWith("worker positions") || m.startsWith("date fell") || m.startsWith("title audit")) log.info("  note: " + m + ": " + String.format("%,d", misc.get(m)));
        }
        if (!dateSamples.isEmpty()) log.warn("  unparsable date samples: " + dateSamples);
        log.info("  Designation level - how decided (records):");
        for (Map.Entry<String, Long> e : levelSrc.sortedByValueDesc()) log.info(String.format("      %,10d  %s", e.getValue(), e.getKey()));
        log.info("  Stack - how decided (records):");
        for (Map.Entry<String, Long> e : stackSrc.sortedByValueDesc()) log.info(String.format("      %,10d  %s", e.getValue(), e.getKey()));
        log.info("  Stack rule hits (title rules, top 20):");
        int n = 0;
        for (Map.Entry<String, Long> e : ruleHits.sortedByValueDesc()) {
            if (n++ >= 20) break;
            String lab = e.getKey().length() > 110 ? e.getKey().substring(0, 110) + "..." : e.getKey();
            log.info(String.format("      %,10d  %s", e.getValue(), lab));
        }
        log.info("  Stack distribution of certified worker positions (before tech filter):");
        for (Map.Entry<String, Long> e : allStack.sortedByValueDesc()) log.info(String.format("      %-16s %,12d", e.getKey(), e.getValue()));
        log.info("  Non-tech records excluded from main output: " + String.format("%,d", misc.get("excluded non-tech records"))
                + " (" + String.format("%,d", misc.get("excluded non-tech positions")) + " positions)");

        // ---- build monthly + annual row sets
        log.section("STEP 4 - Aggregate and write outputs");
        List<OutRow> monthly = new ArrayList<>();
        Map<String, OutRow> annualMap = new HashMap<>();
        for (Map.Entry<String, Agg> e : aggs.entrySet()) {
            String[] k = e.getKey().split(SEP, -1);
            Agg a = e.getValue();
            OutRow m = new OutRow(k[0], k[1], k[2], k[3]);
            m.add(a);
            monthly.add(m);
            final String year = (fiscalYear && Integer.parseInt(k[1].substring(5, 7)) >= 10)
                    ? String.valueOf(Integer.parseInt(k[1].substring(0, 4)) + 1) : k[1].substring(0, 4);
            annualMap.computeIfAbsent(k[0] + SEP + year + SEP + k[2] + SEP + k[3], x -> new OutRow(k[0], year, k[2], k[3])).add(a);
        }
        List<OutRow> annual = new ArrayList<>(annualMap.values());
        Map<String, String> displayName = new HashMap<>();
        for (Map.Entry<String, Emp> e : emps.entrySet()) displayName.put(e.getKey(), e.getValue().modalName());
        Comparator<OutRow> cmp = (a, b) -> {
            int c = displayName.get(a.client).compareToIgnoreCase(displayName.get(b.client));
            if (c != 0) return c;
            c = a.client.compareTo(b.client);
            if (c != 0) return c;
            c = a.period.compareTo(b.period);
            if (c != 0) return c;
            c = Integer.compare(levelRank(a.level), levelRank(b.level));
            return c != 0 ? c : a.stack.compareTo(b.stack);
        };
        annual.sort(cmp);
        monthly.sort(cmp);

        Map<String, Long> clientYearTotal = new HashMap<>();
        Map<String, Long> clientTotal = new HashMap<>();
        for (OutRow o : annual) {
            clientYearTotal.merge(o.client + SEP + o.period, o.positions, Long::sum);
            clientTotal.merge(o.client, o.positions, Long::sum);
        }

        // ---- annual main file + IT/consulting subset
        String[] hdr = {"Client", "Client Key", "Yearly Revenue (USD)", "Year", "Designation Level", "Stack", "Resource Count (worker positions)",
                "LCA Filings", "New Employment Positions", "Continued Employment Positions", "Client Year Total Resource Count",
                "Employer NAICS (modal)", "Is IT/Consulting (NAICS 5415/5416)", "H-1B Dependent", "Avg Annual Wage USD (position-weighted)"};
        long revHit = 0, rows = 0, itRows = 0;
        long depRows = 0;
        try (BufferedWriter w = writer(out.resolve("workforce_demand.csv")); BufferedWriter wc = writer(out.resolve("workforce_demand_it_consulting.csv"));
             BufferedWriter wd = writer(out.resolve("workforce_demand_h1b_dependent.csv"))) {
            line(w, (Object[]) hdr);
            line(wc, (Object[]) hdr);
            line(wd, (Object[]) hdr);
            for (OutRow o : annual) {
                Emp e = emps.get(o.client);
                String rev = revenue.containsKey(o.client + SEP + o.period) ? String.format(Locale.ROOT, "%.0f", revenue.get(o.client + SEP + o.period)) : NA;
                if (!rev.equals(NA)) revHit++;
                String[] f = {displayName.get(o.client), o.client, rev, o.period, o.level, o.stack, String.valueOf(o.positions), String.valueOf(o.filings),
                        String.valueOf(o.newPos), String.valueOf(o.contPos), String.valueOf(clientYearTotal.get(o.client + SEP + o.period)),
                        e.modalNaics(), e.isIt() ? "Y" : "N", e.dependent ? "Y" : "N",
                        o.wagePos > 0 ? String.format(Locale.ROOT, "%.0f", o.wageSum / o.wagePos) : ""};
                line(w, (Object[]) f);
                rows++;
                if (e.isIt() || e.dependent) { line(wc, (Object[]) f); itRows++; }
                if (e.dependent) { line(wd, (Object[]) f); depRows++; }
            }
        }
        log.info("  workforce_demand_h1b_dependent.csv    : " + String.format("%,d", depRows) + " rows (employers DOL flags as H-1B dependent: typical outsourcing/consulting firms)");
        log.info("  workforce_demand.csv                  : " + String.format("%,d", rows) + " rows (client x year x level x stack)");
        log.info("  workforce_demand_it_consulting.csv    : " + String.format("%,d", itRows) + " rows (NAICS 5415/5416 or H-1B dependent employers)");
        if (revenuePath != null) {
            log.info("  revenue filled for " + String.format("%,d", revHit) + " of " + rows + " rows (rest = NA)");
            Set<String> present = new HashSet<>();
            for (OutRow o : annual) present.add(o.client + SEP + o.period);
            long unmatched = 0;
            List<String> ex = new ArrayList<>();
            for (String k : revenue.keySet()) {
                if (!present.contains(k)) { unmatched++; if (ex.size() < 5) ex.add(k.replace(SEP, " / ")); }
            }
            if (unmatched > 0) log.warn("  revenue rows matching no client/year in the output (check spelling): " + unmatched + ", e.g. " + ex);
        }

        // ---- monthly
        try (BufferedWriter w = writer(out.resolve("workforce_demand_monthly.csv"))) {
            line(w, "Client", "Client Key", "Month", "Designation Level", "Stack", "Resource Count (worker positions)", "LCA Filings", "New Employment Positions");
            for (OutRow o : monthly) line(w, displayName.get(o.client), o.client, o.period, o.level, o.stack, o.positions, o.filings, o.newPos);
        }
        log.info("  workforce_demand_monthly.csv          : " + String.format("%,d", monthly.size()) + " rows (client x month x level x stack) - for time-series models");

        // ---- client-year summary in the advisor's layout
        Map<String, List<OutRow>> byCY = new LinkedHashMap<>();
        for (OutRow o : annual) byCY.computeIfAbsent(o.client + SEP + o.period, k -> new ArrayList<>()).add(o);
        try (BufferedWriter w = writer(out.resolve("client_year_summary.csv"))) {
            line(w, "Client", "Client Key", "Yearly Revenue (USD)", "Year", "Resource Count", "Is IT/Consulting", "H-1B Dependent", "Level|Stack|Count breakdown");
            for (Map.Entry<String, List<OutRow>> en : byCY.entrySet()) {
                List<OutRow> l = new ArrayList<>(en.getValue());
                OutRow f0 = l.get(0);
                l.sort((a, b) -> b.positions != a.positions ? Long.compare(b.positions, a.positions) : (a.level + a.stack).compareTo(b.level + b.stack));
                StringBuilder bd = new StringBuilder();
                for (OutRow o : l) { if (bd.length() > 0) bd.append("; "); bd.append(o.level).append('|').append(o.stack).append('|').append(o.positions); }
                Emp e = emps.get(f0.client);
                String rev = revenue.containsKey(f0.client + SEP + f0.period) ? String.format(Locale.ROOT, "%.0f", revenue.get(f0.client + SEP + f0.period)) : NA;
                line(w, displayName.get(f0.client), f0.client, rev, f0.period, clientYearTotal.get(en.getKey()), e.isIt() ? "Y" : "N", e.dependent ? "Y" : "N", bd.toString());
            }
        }
        log.info("  client_year_summary.csv               : " + String.format("%,d", byCY.size()) + " rows (client x year)");

        // ---- revenue template for top IT/consulting clients
        TreeSet<String> years = new TreeSet<>();
        for (OutRow o : annual) years.add(o.period);
        List<Map.Entry<String, Long>> top = new ArrayList<>(clientTotal.entrySet());
        top.sort((a, b) -> Long.compare(b.getValue(), a.getValue()));
        int tn = 0;
        try (BufferedWriter w = writer(out.resolve("revenue_lookup_template.csv"))) {
            line(w, "Client", "Year", "Yearly Revenue (USD)", "Source / note");
            for (Map.Entry<String, Long> en : top) {
                Emp e = emps.get(en.getKey());
                if (!(e.isIt() || e.dependent)) continue;
                if (tn++ >= 150) break;
                for (String y : years) line(w, displayName.get(en.getKey()), y, "", "");
            }
        }
        log.info("  revenue_lookup_template.csv           : top " + Math.min(tn, 150) + " IT/consulting employers x " + years.size()
                + " years - fill revenue from annual reports, then re-run with --revenue=<file>");

        // ---- classification audit + sample
        List<Map.Entry<String, TitleAud>> ta = new ArrayList<>(titleAudit.entrySet());
        ta.sort((a, b) -> Long.compare(b.getValue().positions, a.getValue().positions));
        try (BufferedWriter w = writer(out.resolve("title_stack_audit.csv"))) {
            line(w, "Job Title (normalised)", "SOC Code", "Stack", "Stack Source", "Rule", "Records", "Worker Positions");
            for (int i = 0; i < Math.min(5000, ta.size()); i++) {
                String[] k = ta.get(i).getKey().split(SEP, -1);
                TitleAud t = ta.get(i).getValue();
                line(w, k[0], k.length > 1 ? k[1] : "", t.stack, t.source, t.rule, t.records, t.positions);
            }
        }
        log.info("  title_stack_audit.csv                 : top " + Math.min(5000, ta.size()) + " of " + String.format("%,d", ta.size())
                + " distinct title+SOC combinations with the stack each received - review this with the advisor");
        try (BufferedWriter w = writer(out.resolve("classification_sample.csv"))) {
            line(w, "case_number", "employer", "job_title", "soc_code", "pw_level", "date", "positions", "level", "level_source", "stack",
                    "stack_source", "stack_rule", "annual_wage_usd", "included_in_output");
            for (String[] s : sample) line(w, (Object[]) s);
        }
        log.info("  classification_sample.csv             : random sample of " + sample.size() + " certified records with every decision");
        if (trace) log.info("  lca_trace.csv                         : one row per certified record");

        // ---- summaries
        long total = 0, totalNew = 0, totalCont = 0;
        for (OutRow o : annual) { total += o.positions; totalNew += o.newPos; totalCont += o.contPos; }
        log.section("STEP 5 - Result summary (main output = included records)");
        log.info("  Worker positions in output : " + String.format("%,d", total) + "   distinct employers: " + String.format("%,d", clientTotal.size())
                + "   years: " + years);
        log.info("  Employers flagged IT/consulting by NAICS: " + emps.values().stream().filter(Emp::isIt).count()
                + ", H-1B dependent: " + emps.values().stream().filter(e -> e.dependent).count());
        log.info("  New vs continued employment positions: new=" + String.format("%,d", totalNew) + ", continued=" + String.format("%,d", totalCont));
        log.info("");

        Map<String, Counter> yStack = new TreeMap<>(), yLevel = new TreeMap<>();
        Counter stkTot = new Counter(), lvlTot = new Counter();
        Map<String, long[]> yearTot = new TreeMap<>();
        for (OutRow o : annual) {
            yStack.computeIfAbsent(o.period, k -> new Counter()).add(o.stack, o.positions);
            yLevel.computeIfAbsent(o.period, k -> new Counter()).add(o.level, o.positions);
            stkTot.add(o.stack, o.positions);
            lvlTot.add(o.level, o.positions);
            long[] yt = yearTot.computeIfAbsent(o.period, k -> new long[3]);
            yt[0] += o.positions; yt[1] += o.filings; yt[2] += o.newPos;
        }
        log.info("  Resource Count by year");
        log.info(String.format("      %-6s %12s %12s %14s", "Year", "Positions", "LCA filings", "New positions"));
        for (Map.Entry<String, long[]> e : yearTot.entrySet()) log.info(String.format("      %-6s %,12d %,12d %,14d", e.getKey(), e.getValue()[0], e.getValue()[1], e.getValue()[2]));
        log.info("");
        log.info("  Resource Count by Stack x Year (rising / declining stacks)");
        StringBuilder h = new StringBuilder(String.format("      %-16s", "Stack"));
        for (String y : years) h.append(String.format("%11s", y));
        log.info(h.toString());
        for (Map.Entry<String, Long> s : stkTot.sortedByValueDesc()) {
            StringBuilder sb = new StringBuilder(String.format("      %-16s", s.getKey()));
            for (String y : years) sb.append(String.format("%,11d", yStack.get(y) == null ? 0 : yStack.get(y).get(s.getKey())));
            log.info(sb.toString());
        }
        log.info("");
        log.info("  Resource Count by Designation Level x Year");
        h = new StringBuilder(String.format("      %-12s", "Level"));
        for (String y : years) h.append(String.format("%11s", y));
        log.info(h.toString());
        for (String L : LEVEL_ORDER) {
            StringBuilder sb = new StringBuilder(String.format("      %-12s", L));
            for (String y : years) sb.append(String.format("%,11d", yLevel.get(y) == null ? 0 : yLevel.get(y).get(L)));
            log.info(sb.toString());
        }
        log.info("");
        log.info("  Top 15 employers by Resource Count (all years)");
        topClients(top, displayName, "all");
        log.info("  Top 15 H-1B-dependent employers (DOL flag; typical outsourcing/consulting firms)");
        topClients(top, displayName, "dep");
        log.info("  Top 15 employers with IT/consulting NAICS code (5415/5416; also includes software product companies)");
        topClients(top, displayName, "it");
        coverageCheck();

        log.section("DATA LIMITATIONS - read before presenting");
        log.info("  1. Yearly Revenue is not in DOL data -> 'NA' unless --revenue=<file> is supplied (see revenue_lookup_template.csv).");
        log.info("  2. Resource Count = certified worker positions requested on LCAs. An LCA is an attestation to hire an H-1B worker; it is NOT proof");
        log.info("     the person was hired/deployed, and it covers only visa-dependent hiring in the US, not a firm's whole workforce.");
        log.info("  3. Client = the employer on the LCA. For consultancies/staffing firms this is the consultancy; end-client names are not in this data.");
        log.info("  4. Client churn is NOT observable here. Declining/ceasing filings by an employer is only a weak proxy for lost demand.");
        log.info("  5. Designation Level: title keywords first (architect, manager/director, senior/lead/principal/staff, junior/intern), then DOL prevailing-wage");
        log.info("     level (I=Junior, II=Mid, III/IV=Senior). Wage level reflects the offered job's requirements, not the person's seniority.");
        log.info("  6. Stack: LCAs have no job description. Stack comes from the job-title rules plus the SOC occupation code; generic titles such as");
        log.info("     'Software Developer' cannot be split into FE/BE and land in Software-Other. Review title_stack_audit.csv.");
        log.info("  7. Employer names are normalised (case, punctuation, legal suffixes such as INC/LLC/LTD, trailing US/USA) so spellings merge;");
        log.info("     different legal entities of one group (e.g. separate US and India subsidiaries) can still appear as separate clients.");
        log.info("  8. Put ALL quarterly files (Q1-Q4) of every fiscal year in the input folder: the DOL files seen so far hold only their own quarter, with");
        log.info("     thousands of empty formatted rows after the data. Duplicates across files are removed by CASE_NUMBER (newer file wins). See COVERAGE CHECK.");
    }

    private void topClients(List<Map.Entry<String, Long>> sorted, Map<String, String> names, String mode) {
        int shown = 0;
        for (Map.Entry<String, Long> e : sorted) {
            if (shown >= 15) break;
            Emp em = emps.get(e.getKey());
            if (mode.equals("dep") && !em.dependent) continue;
            if (mode.equals("it") && !em.isIt()) continue;
            String tags = (em.isIt() ? " [IT-NAICS]" : "") + (em.dependent ? " [H-1B-dependent]" : "");
            log.info(String.format("      %,9d  %s%s", e.getValue(), names.get(e.getKey()), tags));
            shown++;
        }
    }

    /** Warns when a fiscal year (Oct-Sep) has fewer than 12 months of data, e.g. because a quarterly file is missing. */
    private void coverageCheck() {
        if (!failedFiles.isEmpty()) {
            log.section("FILES THAT COULD NOT BE READ - results below are missing their data");
            for (String f : failedFiles) log.warn("  " + f);
        }
        log.section("COVERAGE CHECK - months with certified H-1B records per fiscal year (Oct-Sep, by " + (dateReceived ? "received" : "decision") + " date)");
        for (Map.Entry<Integer, TreeSet<String>> e : coverage.entrySet()) {
            TreeSet<String> m = e.getValue();
            log.info(String.format("  FY%d: %2d of 12 months  %s", e.getKey(), m.size(), m));
            if (m.size() < 12) {
                log.warn("  FY" + e.getKey() + " is incomplete (" + m.size() + "/12 months). If a quarterly file is missing, add it: in the DOL files seen so far "
                        + "each quarterly file (including Q4) holds only the determinations of its own quarter. Annual totals are NOT comparable across years until every year has 12 months.");
            }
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
                new Rule("?GATE", "\\b(developer|engineer|programmer|architect|analyst|consultant|technical lead)\\b"),
        };

        /** SOC 2010/2018 code (7 chars, e.g. 15-1252) -> stack, or null when the code is not an IT occupation. */
        static String socStack(String soc) {
            switch (soc) {
                case "15-1253": return "QA";
                case "15-1212": case "15-1122": return "Security";
                case "15-1242": case "15-1243": case "15-1141": return "Data-Eng";
                case "15-2051": case "15-2098": case "15-1221": case "15-1111": return "Data-AI";
                case "15-1254": case "15-1134": return "FullStack";
                case "15-1255": return "FE";
                case "15-1244": case "15-1231": case "15-1232": case "15-1241": case "15-1142": case "15-1152": case "15-1151": case "11-3021": return "IT-Ops";
                case "15-1211": case "15-1121": return "IT-Analyst";
                case "15-1251": case "15-1252": case "15-1131": case "15-1132": case "15-1133": case "15-1299": case "15-1199": return "Software-Other";
                default: return soc.startsWith("15-") ? "Software-Other" : null;
            }
        }

        static Cls stack(String title, String soc) {
            String socStack = socStack(soc);
            boolean socKnown = !soc.isEmpty();
            boolean socTech = socStack != null;
            for (Rule r : RULES) {
                if (!r.p.matcher(title).find()) continue;
                if (r.stack.equals("?GATE")) {
                    if (socTech) return new Cls(socStack, "soc (generic title, IT occupation code)", r.label);
                    return new Cls(NON_TECH, socKnown ? "generic title, SOC not IT" : "generic title, no SOC", null);
                }
                if (socKnown && !socTech && !r.stack.equals("ERP-CRM")) return new Cls(NON_TECH, "title matched " + r.stack + " but SOC not IT", null);
                if (r.stack.equals("Software-Other") && socTech && !socStack.equals("Software-Other")) {
                    return new Cls(socStack, "soc (more specific than generic software title)", r.label);
                }
                return new Cls(r.stack, "title", r.label);
            }
            if (socTech) return new Cls(socStack, "soc (no title rule)", null);
            return new Cls(NON_TECH, "no title rule and SOC not IT", null);
        }

        private static final Pattern ARCH = Pattern.compile("\\barchitect\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern MGMT = Pattern.compile("\\b(manager|director|head of|vp|vice president|chief|cto|cio|president)\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern SENIOR = Pattern.compile("\\b(senior|sr|lead|principal|staff)\\b", Pattern.CASE_INSENSITIVE);
        private static final Pattern JUNIOR = Pattern.compile("\\b(junior|jr|intern|internship|graduate|entry[ -]level|trainee|apprentice)\\b", Pattern.CASE_INSENSITIVE);

        /** returns {level, source} */
        static String[] level(String title, String pw) {
            if (ARCH.matcher(title).find()) return new String[]{"Architect", "title keyword"};
            if (MGMT.matcher(title).find()) return new String[]{"Management", "title keyword"};
            if (SENIOR.matcher(title).find()) return new String[]{"Senior", "title keyword"};
            if (JUNIOR.matcher(title).find()) return new String[]{"Junior", "title keyword"};
            switch (pw) {
                case "I": return new String[]{"Junior", "DOL prevailing wage level I"};
                case "II": return new String[]{"Mid", "DOL prevailing wage level II"};
                case "III": return new String[]{"Senior", "DOL prevailing wage level III"};
                case "IV": return new String[]{"Senior", "DOL prevailing wage level IV"};
                default: return new String[]{"Unspecified", "no title keyword and no wage level"};
            }
        }
    }

    // ====================================================================================== parsing helpers
    private static final Set<String> SUFFIX = new HashSet<>(Arrays.asList("INC", "LLC", "LLP", "LP", "LTD", "LIMITED", "CORP", "CORPORATION", "CO",
            "COMPANY", "PLC", "PVT", "PRIVATE", "PC", "PA", "LC", "US", "USA", "NA", "GROUP"));

    /** Normalise an employer name so spelling/legal-suffix variants merge into one client key. */
    static String normName(String s) {
        String u = s.toUpperCase(Locale.ROOT).replace(".", "").replace("'", "").replaceAll("[^A-Z0-9 ]", " ").trim().replaceAll("\\s+", " ");
        if (u.isEmpty()) return "";
        List<String> t = new ArrayList<>(Arrays.asList(u.split(" ")));
        if (t.size() > 1 && t.get(0).equals("THE")) t.remove(0);
        while (t.size() > 1 && SUFFIX.contains(t.get(t.size() - 1))) t.remove(t.size() - 1);
        return String.join(" ", t);
    }

    static String norm(String h) {
        return h == null ? "" : h.replace("﻿", "").trim().toUpperCase(Locale.ROOT).replace(' ', '_');
    }

    static String socOf(String s) {
        s = s.trim();
        return s.length() >= 7 ? s.substring(0, 7) : s;
    }

    static long parseLongSafe(String s, long dflt) {
        if (s == null || s.isEmpty()) return dflt;
        try { return (long) Double.parseDouble(s.replace(",", "").trim()); } catch (NumberFormatException e) { return dflt; }
    }

    static Double parseMoney(String s) {
        if (s == null) return null;
        String t = s.trim().toUpperCase(Locale.ROOT).replace("$", "").replace(",", "").replace("USD", "").trim();
        if (t.isEmpty()) return null;
        double mult = 1;
        if (t.endsWith("B")) { mult = 1e9; t = t.substring(0, t.length() - 1).trim(); }
        else if (t.endsWith("M")) { mult = 1e6; t = t.substring(0, t.length() - 1).trim(); }
        else if (t.endsWith("K")) { mult = 1e3; t = t.substring(0, t.length() - 1).trim(); }
        try { return Double.parseDouble(t) * mult; } catch (NumberFormatException e) { return null; }
    }

    private static final Pattern NUM = Pattern.compile("^\\d{1,6}(\\.\\d+)?$");
    private static final Pattern YMD8 = Pattern.compile("^(19|20)\\d{6}$");
    private static final Pattern ISO = Pattern.compile("^(\\d{4})-(\\d{2})-(\\d{2}).*");
    private static final Pattern MDY = Pattern.compile("^(\\d{1,2})/(\\d{1,2})/(\\d{2,4}).*");
    private static final DateTimeFormatter[] DFS = {
            DateTimeFormatter.ofPattern("d-MMM-yyyy", Locale.ENGLISH), DateTimeFormatter.ofPattern("d-MMM-yy", Locale.ENGLISH),
            DateTimeFormatter.ofPattern("MMM d, yyyy", Locale.ENGLISH)};

    /** Handles Excel serial numbers, ISO dates, M/d/yyyy, yyyyMMdd and d-MMM-yyyy. Returns null when unparsable or out of range. */
    static LocalDate parseDate(String s) {
        if (s == null) return null;
        s = s.trim();
        if (s.isEmpty()) return null;
        try {
            LocalDate d = null;
            Matcher m;
            if (YMD8.matcher(s).matches()) d = LocalDate.of(Integer.parseInt(s.substring(0, 4)), Integer.parseInt(s.substring(4, 6)), Integer.parseInt(s.substring(6, 8)));
            else if (NUM.matcher(s).matches()) {
                double v = Double.parseDouble(s);
                if (v >= 20000 && v <= 80000) d = LocalDate.of(1899, 12, 30).plusDays((long) Math.floor(v));
            } else if ((m = ISO.matcher(s)).matches()) d = LocalDate.of(Integer.parseInt(m.group(1)), Integer.parseInt(m.group(2)), Integer.parseInt(m.group(3)));
            else if ((m = MDY.matcher(s)).matches()) {
                int y = Integer.parseInt(m.group(3));
                if (y < 100) y += 2000;
                d = LocalDate.of(y, Integer.parseInt(m.group(1)), Integer.parseInt(m.group(2)));
            } else {
                for (DateTimeFormatter f : DFS) {
                    try { d = LocalDate.parse(s, f); break; } catch (Exception ignored) { }
                }
            }
            return (d != null && d.getYear() >= 2000 && d.getYear() <= 2100) ? d : null;
        } catch (Exception e) {
            return null;
        }
    }

    /** Annualised offered wage in USD, or null when unit/amount is missing or outside 15k-2M. */
    static Double annualWage(String from, String to, String unit) {
        Double v = parseMoney(from);
        if (v == null || v <= 0) v = parseMoney(to);
        if (v == null || v <= 0) return null;
        String u = unit.toUpperCase(Locale.ROOT);
        double f;
        if (u.contains("HOUR")) f = 2080;
        else if (u.contains("BI")) f = 26;
        else if (u.contains("WEEK")) f = 52;
        else if (u.contains("MONTH")) f = 12;
        else if (u.contains("YEAR")) f = 1;
        else return null;
        double a = v * f;
        return (a >= 15000 && a <= 2_000_000) ? a : null;
    }

    static long hash64(String s) {
        long h = 0xcbf29ce484222325L;
        for (int i = 0; i < s.length(); i++) { h ^= s.charAt(i); h *= 0x100000001b3L; }
        return h;
    }

    // ====================================================================================== data classes
    static final class Agg { long positions, filings, newPos, contPos, wagePos; double wageSum; }

    static final class OutRow {
        final String client, period, level, stack;
        long positions, filings, newPos, contPos, wagePos;
        double wageSum;
        OutRow(String c, String p, String l, String s) { client = c; period = p; level = l; stack = s; }
        void add(Agg a) { positions += a.positions; filings += a.filings; newPos += a.newPos; contPos += a.contPos; wageSum += a.wageSum; wagePos += a.wagePos; }
    }

    static final class Emp {
        final Map<String, Integer> names = new HashMap<>(4);
        final Map<String, Integer> naics = new HashMap<>(4);
        boolean dependent;
        long positions;
        String modalName() { return modal(names, "(unknown)"); }
        String modalNaics() { return modal(naics, ""); }
        boolean isIt() { String n = modalNaics(); return n.startsWith("5415") || n.startsWith("5416"); }
        private static String modal(Map<String, Integer> m, String dflt) {
            String best = dflt;
            int bc = -1;
            for (Map.Entry<String, Integer> e : m.entrySet()) {
                if (e.getValue() > bc || (e.getValue() == bc && e.getKey().compareTo(best) < 0)) { best = e.getKey(); bc = e.getValue(); }
            }
            return best;
        }
    }

    static final class TitleAud { String stack, source, rule; long records, positions; }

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

    /** Memory-light set of 64-bit hashes (open addressing) used to de-duplicate millions of case numbers. */
    static final class LongSet {
        private long[] t;
        private int size;
        LongSet(int cap) { int n = 16; while (n < cap) n <<= 1; t = new long[n]; }
        boolean add(long v) {
            if (v == 0) v = 1;
            if ((size + 1) * 2 > t.length) grow();
            int m = t.length - 1, i = mix(v) & m;
            while (t[i] != 0) { if (t[i] == v) return false; i = (i + 1) & m; }
            t[i] = v; size++;
            return true;
        }
        private void grow() {
            long[] old = t;
            t = new long[old.length * 2];
            int m = t.length - 1;
            for (long v : old) if (v != 0) { int i = mix(v) & m; while (t[i] != 0) i = (i + 1) & m; t[i] = v; }
        }
        private static int mix(long v) { v ^= v >>> 33; v *= 0xff51afd7ed558ccdL; v ^= v >>> 33; return (int) v; }
    }

    // ====================================================================================== output helpers
    static BufferedWriter writer(Path p) throws IOException {
        return new BufferedWriter(new OutputStreamWriter(Files.newOutputStream(p), StandardCharsets.UTF_8), 1 << 16);
    }

    static String esc(String s) {
        if (s == null) return "";
        if (s.indexOf(',') >= 0 || s.indexOf('"') >= 0 || s.indexOf('\n') >= 0 || s.indexOf('\r') >= 0) return '"' + s.replace("\"", "\"\"") + '"';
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

    // ====================================================================================== readers (CSV + XLSX)
    interface RecordSource extends Closeable {
        String[] next() throws IOException;
        void setWanted(boolean[] wanted);
    }

    /** RFC-4180 reader: quoted fields, escaped quotes, embedded commas/newlines, CRLF. */
    static final class CsvReader implements RecordSource {
        private final Reader in;
        private final char[] buf = new char[1 << 16];
        private int pos = 0, lim = 0;

        CsvReader(Path p) throws IOException { in = new InputStreamReader(Files.newInputStream(p), StandardCharsets.UTF_8); }

        public void setWanted(boolean[] w) { }

        private int read() throws IOException {
            if (pos >= lim) {
                lim = in.read(buf, 0, buf.length);
                pos = 0;
                if (lim <= 0) { lim = 0; return -1; }
            }
            return buf[pos++];
        }

        public String[] next() throws IOException {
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
                } else if (c == '"' && sb.length() == 0) inQuotes = true;
                else if (c == ',') { fields.add(sb.toString()); sb.setLength(0); }
                else if (c == '\n') {
                    fields.add(sb.toString());
                    if (fields.size() == 1 && fields.get(0).isEmpty()) { fields.clear(); any = false; continue; } // blank line
                    return fields.toArray(new String[0]);
                } else if (c != '\r') sb.append((char) c);
            }
            if (!any) return null;
            fields.add(sb.toString());
            return fields.toArray(new String[0]);
        }

        public void close() throws IOException { in.close(); }
    }

    /** Streaming reader for the first worksheet of an .xlsx file (zip + StAX; no external libraries). */
    static final class XlsxReader implements RecordSource {
        private ZipFile zip;
        private InputStream sheetIn;
        private XMLStreamReader sx;
        private String[] shared = new String[0];
        private boolean[] wanted;

        XlsxReader(Path p) throws IOException {
            zip = new ZipFile(p.toFile());
            try {
                shared = loadShared();
                ZipEntry e = zip.getEntry(firstSheetPath());
                if (e == null) throw new IOException("worksheet not found inside " + p.getFileName());
                sheetIn = zip.getInputStream(e);
                sx = factory().createXMLStreamReader(sheetIn);
            } catch (XMLStreamException ex) {
                zip.close();
                throw new IOException("Cannot parse xlsx " + p.getFileName() + ": " + ex.getMessage(), ex);
            }
        }

        public void setWanted(boolean[] w) { wanted = w; }

        private static XMLInputFactory factory() {
            XMLInputFactory f = XMLInputFactory.newInstance();
            f.setProperty(XMLInputFactory.IS_COALESCING, Boolean.TRUE);
            f.setProperty(XMLInputFactory.SUPPORT_DTD, Boolean.FALSE);                 // untrusted input: no DTDs
            f.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, Boolean.FALSE);
            return f;
        }

        private String[] loadShared() throws IOException, XMLStreamException {
            ZipEntry e = zip.getEntry("xl/sharedStrings.xml");
            if (e == null) return new String[0];
            List<String> list = new ArrayList<>();
            try (InputStream is = zip.getInputStream(e)) {
                XMLStreamReader r = factory().createXMLStreamReader(is);
                StringBuilder sb = null;
                int rph = 0;
                boolean inT = false;
                while (r.hasNext()) {
                    int ev = r.next();
                    if (ev == XMLStreamConstants.START_ELEMENT) {
                        String n = r.getLocalName();
                        if (n.equals("si")) sb = new StringBuilder();
                        else if (n.equals("rPh")) rph++;
                        else if (n.equals("t") && sb != null && rph == 0) inT = true;
                    } else if (ev == XMLStreamConstants.CHARACTERS || ev == XMLStreamConstants.CDATA) {
                        if (inT && sb != null) sb.append(r.getText());
                    } else if (ev == XMLStreamConstants.END_ELEMENT) {
                        String n = r.getLocalName();
                        if (n.equals("si")) { list.add(sb == null ? "" : sb.toString()); sb = null; }
                        else if (n.equals("rPh")) rph--;
                        else if (n.equals("t")) inT = false;
                    }
                }
                r.close();
            }
            return list.toArray(new String[0]);
        }

        private String firstSheetPath() throws IOException, XMLStreamException {
            String rid = null;
            ZipEntry wb = zip.getEntry("xl/workbook.xml");
            if (wb != null) {
                try (InputStream is = zip.getInputStream(wb)) {
                    XMLStreamReader r = factory().createXMLStreamReader(is);
                    while (r.hasNext() && rid == null) {
                        if (r.next() == XMLStreamConstants.START_ELEMENT && r.getLocalName().equals("sheet")) {
                            for (int i = 0; i < r.getAttributeCount(); i++) if (r.getAttributeLocalName(i).equals("id")) rid = r.getAttributeValue(i);
                        }
                    }
                    r.close();
                }
            }
            ZipEntry rels = zip.getEntry("xl/_rels/workbook.xml.rels");
            if (rid != null && rels != null) {
                try (InputStream is = zip.getInputStream(rels)) {
                    XMLStreamReader r = factory().createXMLStreamReader(is);
                    while (r.hasNext()) {
                        if (r.next() == XMLStreamConstants.START_ELEMENT && r.getLocalName().equals("Relationship") && rid.equals(r.getAttributeValue(null, "Id"))) {
                            String t = r.getAttributeValue(null, "Target");
                            r.close();
                            if (t != null) return t.startsWith("/") ? t.substring(1) : "xl/" + t;
                            break;
                        }
                    }
                }
            }
            return "xl/worksheets/sheet1.xml";
        }

        private static int colIndex(String ref) {
            int c = 0;
            for (int i = 0; i < ref.length(); i++) {
                char ch = ref.charAt(i);
                if (ch < 'A' || ch > 'Z') break;
                c = c * 26 + (ch - 'A' + 1);
            }
            return c - 1;
        }

        public String[] next() throws IOException {
            try {
                ArrayList<String> row = null;
                int col = -1;
                String type = null;
                boolean inV = false, inIs = false, inT = false;
                StringBuilder vb = new StringBuilder();
                while (sx.hasNext()) {
                    int ev = sx.next();
                    if (ev == XMLStreamConstants.START_ELEMENT) {
                        String n = sx.getLocalName();
                        if (n.equals("row")) row = new ArrayList<>();
                        else if (n.equals("c")) {
                            String ref = sx.getAttributeValue(null, "r");
                            col = ref == null ? (row == null ? 0 : row.size()) : colIndex(ref);
                            type = sx.getAttributeValue(null, "t");
                            vb.setLength(0);
                        } else if (n.equals("v")) inV = true;
                        else if (n.equals("is")) inIs = true;
                        else if (n.equals("t") && inIs) inT = true;
                    } else if (ev == XMLStreamConstants.CHARACTERS || ev == XMLStreamConstants.CDATA) {
                        if (inV || (inIs && inT)) vb.append(sx.getText());
                    } else if (ev == XMLStreamConstants.END_ELEMENT) {
                        String n = sx.getLocalName();
                        if (n.equals("v")) inV = false;
                        else if (n.equals("t")) inT = false;
                        else if (n.equals("is")) inIs = false;
                        else if (n.equals("c")) {
                            if (row != null && col >= 0 && (wanted == null || (col < wanted.length && wanted[col]))) {
                                String raw = vb.toString();
                                String val = raw;
                                if ("s".equals(type)) {
                                    int si = Integer.parseInt(raw.trim());
                                    val = si >= 0 && si < shared.length ? shared[si] : "";
                                }
                                while (row.size() <= col) row.add("");
                                row.set(col, val);
                            }
                        } else if (n.equals("row")) {
                            return row == null ? new String[0] : row.toArray(new String[0]);
                        }
                    }
                }
                return null;
            } catch (XMLStreamException e) {
                throw new IOException("xlsx parse error: " + e.getMessage(), e);
            }
        }

        public void close() throws IOException {
            try { if (sx != null) sx.close(); } catch (XMLStreamException ignored) { }
            if (sheetIn != null) sheetIn.close();
            if (zip != null) zip.close();
        }
    }

    // ====================================================================================== audit log
    static final class AuditLog implements Closeable {
        private final PrintWriter w;
        private final long t0 = System.currentTimeMillis();

        AuditLog(Path p) throws IOException { w = new PrintWriter(new OutputStreamWriter(Files.newOutputStream(p), StandardCharsets.UTF_8), true); }

        private String ts() { return String.format("[+%7.1fs] ", (System.currentTimeMillis() - t0) / 1000.0); }

        void title(String s) { raw("=".repeat(100)); raw(s); raw("=".repeat(100)); }

        void section(String s) { raw(""); raw("-".repeat(100)); raw(ts() + s); raw("-".repeat(100)); }

        void info(String s) { raw(s); }

        void warn(String s) { raw("WARNING " + s); }

        void progress(String s) { System.out.println(ts() + s); }

        private void raw(String s) { System.out.println(s); w.println(s); }

        public void close() { w.close(); }
    }
}
