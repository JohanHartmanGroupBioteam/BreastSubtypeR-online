# Test-only instrumentation mounted in a disposable comparison worker.
if (!isTRUE(getOption("bounded.trace"))) {
    options(bounded.trace=TRUE)
    ns <- asNamespace("BreastSubtypeR")
    rec <- new.env(parent=baseenv())
    rec$auto <- FALSE
    rec$note <- function(...) cat(..., "\n", file="/tmp/bsr-hosted/worker/calls", append=TRUE)
    options(bounded.rec=rec)
    RNGkind("Mersenne-Twister", "Inversion", "Rejection")
    trace("Mapping", where=ns, print=FALSE, tracer=quote({
        getOption("bounded.rec")$note("MAP", as.integer(RawCounts), as.integer(impute),
            as.integer("Length" %in% names(SummarizedExperiment::rowData(se_obj))), as.integer(include_ssp_ror))
        set.seed(1992026)
    }))
    trace("BS_Multi", where=ns, print=FALSE, tracer=quote({
        getOption("bounded.rec")$note("AUTO_START",sprintf("%.0f",as.numeric(Sys.time())*1000))
        options(bounded.in.auto=TRUE)
        set.seed(20260831)
    }), exit=quote({
        getOption("bounded.rec")$note("AUTO_END",sprintf("%.0f",as.numeric(Sys.time())*1000))
        options(bounded.in.auto=FALSE)
    }))
    trace("BS_parker", where=ns, print=FALSE, tracer=quote({
        if (!isTRUE(getOption("bounded.in.auto"))) set.seed(20260831)
    }))
    trace("BS_cIHC.itr", where=ns, print=FALSE, tracer=quote({
        getOption("bounded.rec")$note(if (isTRUE(getOption("bounded.in.auto"))) "AUTO_ITER" else "ITER",iteration)
    }))
}
