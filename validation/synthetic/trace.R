# Loaded only by the isolated scientific comparison worker.
if (!isTRUE(getOption("bsr.trace.active"))) {
    recorder <- new.env(parent = baseenv())
    recorder$in_auto <- FALSE
    recorder$regime <- getOption("bsr.bench.regime")
    stopifnot(recorder$regime %in% c("raw","norm"))
    recorder$write <- function(event, value) {
        cat(event, value, "\n", sep = "\t", file = "/measure/trace.tsv", append = TRUE)
    }
    options(bsr.trace.active = TRUE, bsr.recorder = recorder)
    recorder$write("upload_option", as.integer(getOption("shiny.maxRequestSize", 5 * 1024^2)))
    RNGkind("Mersenne-Twister", "Inversion", "Rejection")
    namespace <- asNamespace("BreastSubtypeR")
    for (name in c(".read_shiny_metadata", ".read_shiny_expression", "Mapping", "InputCoverage",
                   "BS_parker", "BS_sspbc", "BS_Multi")) {
        entry <- substitute({
            .bsr_rec <- getOption("bsr.recorder")
            .bsr_top <- !.bsr_rec$in_auto
            .bsr_t0 <- proc.time()[["elapsed"]]
            if (NAME == "Mapping") {
                stopifnot(identical(RawCounts, .bsr_rec$regime == "raw"),
                          identical(impute, FALSE), identical(verbose, TRUE))
                .bsr_rec$write("mapping_args", paste(RawCounts, impute, verbose))
                saveRDS(se_obj, "/measure/mapping-input.rds", compress = FALSE)
                Sys.chmod("/measure/mapping-input.rds", "0644")
                set.seed(1992026)
            }
            if (.bsr_top && NAME %in% c("BS_parker","BS_sspbc","BS_Multi")) {
                if (NAME == "BS_parker") stopifnot(isTRUE(hasClinical), identical(Subtype, FALSE),
                    identical(calibration, "Internal"), identical(internal, "medianCtr"))
                if (NAME == "BS_sspbc") stopifnot(identical(ssp.name, "ssp.pam50"))
                if (NAME == "BS_Multi") stopifnot(identical(methods,"AUTO"),
                    identical(hasClinical,FALSE), identical(Subtype,FALSE))
                set.seed(20260831)
                .bsr_rec$write("classifier_args", NAME)
            }
            if (NAME == "BS_Multi") .bsr_rec$in_auto <- TRUE
            .bsr_t0 <- proc.time()[["elapsed"]]  # Exclude comparison setup from component time.
        }, list(NAME = name))
        leave <- substitute({
            if (.bsr_top) .bsr_rec$write(NAME, proc.time()[["elapsed"]] - .bsr_t0)
            if (NAME == "BS_Multi") .bsr_rec$in_auto <- FALSE
        }, list(NAME = name))
        trace(name, tracer = entry, exit = leave, where = namespace, print = FALSE)
    }
}
