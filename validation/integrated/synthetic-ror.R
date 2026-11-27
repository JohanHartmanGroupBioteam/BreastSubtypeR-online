# Direct comparison for additional SSP.ROR outputs in the timed candidate session.
check_ror <- function(mapped_input, regime, ssp_model, exports=NULL) {
    remap <- BreastSubtypeR::Mapping(mapped_input, RawCounts=regime=="raw", impute=FALSE,
                                     include_ssp_ror=TRUE, verbose=FALSE)
    subtype <- BreastSubtypeR::BS_sspbc(remap$se_SSP,ssp_model)
    ror <- BreastSubtypeR::BS_sspbc(remap$se_SSP_ROR,"ssp.ror")
    ids <- colnames(mapped_input)
    stopifnot(identical(rownames(subtype$cl),ids),identical(rownames(ror$cl),ids))
    out <- data.frame(PatientID=ids, Call_5class=subtype$cl[,1], SSP_Call_Prob=subtype$prob[,1],check.names=FALSE)
    for (label in c("Basal","Her2","LumA","LumB","Normal"))
        out[[paste0("SSP_Prob_",label)]] <- subtype$all.probs[[1]][,label]
    out$SSP_Rules_Evaluable <- colSums(!is.na(subtype$rules.matrix))
    out$SSP_Rules_Total <- nrow(subtype$rules.matrix)
    out$SSP_ROR_Bin <- ror$cl[,"21"]
    out$SSP_ROR_Bin_Prob <- ror$prob[,"21"]
    for (bin in sprintf("c%03d",seq(5,90,5)))
        out[[paste0("SSP_ROR_Prob_",bin)]] <- ror$all.probs[["21"]][,bin]
    out$SSP_ROR_Rules_Evaluable <- colSums(!is.na(ror$rules.matrix))
    out$SSP_ROR_Rules_Total <- nrow(ror$rules.matrix)
    if (is.null(exports)) {
        phases <- c("first","cached")
        exports <- setNames(file.path("/work/exports",paste0(regime,"-ror-",phases,".tsv")),phases)
    }
    for (phase in names(exports)) {
        actual <- read.delim(exports[[phase]],
                             comment.char="#",check.names=FALSE,colClasses="character")
        stopifnot(identical(names(out),names(actual)),identical(dim(out),dim(actual)))
        for (key in names(out)) {
            x <- out[[key]]; y <- actual[[key]]
            stopifnot(identical(is.na(x),is.na(y)))
            same <- if (is.numeric(x)) isTRUE(all.equal(as.numeric(x),as.numeric(y),tolerance=1e-12)) else identical(as.character(x),as.character(y))
            if (!same) stop("SSP.ROR comparator mismatch in ",key)
        }
        cat("COMPARE candidate",regime,phase,"SSP.ROR PASS",nrow(out),ncol(out),"\n")
    }
}
