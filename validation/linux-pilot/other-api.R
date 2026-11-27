suppressPackageStartupMessages(library(SummarizedExperiment))
source("/spec/integrated/synthetic-ror.R")
RNGkind("Mersenne-Twister","Inversion","Rejection")
for (key in c("oslo","tcga")) {
    raw <- key=="tcga"
    # Use the same exported inputs as the established direct comparison.
    prefix <- if (raw) "TCGABRCAsub" else "OSLO2EMIT0"
    read_input <- function(suffix, ...) read.delim(system.file("RshinyTest",
        paste0(prefix,"_",suffix,".txt"),package="BreastSubtypeR",mustWork=TRUE),
        check.names=FALSE,...)
    x <- as.matrix(read_input(if(raw) "GEX_RawCounts" else "GEX_log2.FPKM",row.names=1))
    storage.mode(x) <- "double"
    a <- read_input("anno"); rownames(a) <- a$probe
    c <- read_input("clinical"); rownames(c) <- c$PatientID
    se <- SummarizedExperiment(list(counts=x),rowData=S4Vectors::DataFrame(a),colData=S4Vectors::DataFrame(c))
    set.seed(1992026)
    mapped <- BreastSubtypeR::Mapping(se,RawCounts=raw,impute=FALSE,verbose=TRUE)
    set.seed(20260831)
    pred <- BreastSubtypeR::BS_Multi(mapped,methods="AUTO",Subtype=FALSE,hasClinical=FALSE)$res_subtypes
    auto <- data.frame(PatientID=rownames(pred),pred,check.names=FALSE)
    ssp <- BreastSubtypeR::BS_sspbc(mapped$se_SSP,"ssp.pam50")$cl
    calls <- data.frame(PatientID=rownames(ssp),Call_5class=ssp[,1])
    for (kind in c("auto","ssp")) {
        expected <- if(kind=="auto") auto else calls
        actual <- read.delim(paste0("/exports/",key,"-",kind,".tsv"),comment.char="#",colClasses="character",check.names=FALSE)
        stopifnot(identical(names(actual),names(expected)),identical(dim(actual),dim(expected)))
        for (col in names(expected)) {
            v <- expected[[col]]; w <- actual[[col]]
            stopifnot(identical(is.na(v),is.na(w)))
            if(is.numeric(v)) stopifnot(isTRUE(all.equal(as.numeric(v),as.numeric(w),tolerance=1e-14))) else stopifnot(identical(as.character(v),w))
        }
        cat("PARITY",key,kind,nrow(actual),ncol(actual),"\n")
    }
    check_ror(se,if(raw) "raw" else "norm","ssp.pam50",c(full=paste0("/exports/",key,"-full.tsv")))
}
