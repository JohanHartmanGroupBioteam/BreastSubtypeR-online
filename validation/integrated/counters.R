# Disposable focused-test worker; only public API method names and flags are recorded.
if (!isTRUE(getOption("candidate.focus.trace"))) {
    options(candidate.focus.trace = TRUE)
    ns <- asNamespace("BreastSubtypeR")
    trace("Mapping", where=ns, print=FALSE, tracer=quote(
        cat("MAP", as.integer(RawCounts), as.integer(impute), as.integer(include_ssp_ror),
            "\n",file="/measure/counters",append=TRUE)
    ))
    trace("BS_sspbc", where=ns, print=FALSE, tracer=quote(
        cat("SSP", as.character(ssp.name), "\n",file="/measure/counters",append=TRUE)
    ))
}
