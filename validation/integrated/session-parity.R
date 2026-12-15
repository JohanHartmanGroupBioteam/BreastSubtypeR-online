# Recompute each app result directly from the packaged example tables.
library(SummarizedExperiment)
source("/spec/synthetic-ror.R")
tables <- system.file("RshinyTest",package="BreastSubtypeR",mustWork=TRUE)
for (key in c("oslo","tcga")) {
    raw <- key=="tcga"
    prefix <- if (raw) "TCGABRCAsub" else "OSLO2EMIT0"
    read_table <- function(suffix, ...) {
        read.delim(file.path(tables,paste0(prefix,"_",suffix,".txt")),check.names=FALSE,...)
    }
    expr <- as.matrix(read_table(if (raw) "GEX_RawCounts" else "GEX_log2.FPKM",row.names=1))
    annotation <- read_table("anno")
    clinical <- read_table("clinical")
    rownames(annotation) <- annotation$probe
    rownames(clinical) <- clinical$PatientID
    se <- SummarizedExperiment(list(counts=expr),
        rowData=S4Vectors::DataFrame(annotation[rownames(expr),,drop=FALSE]),
        colData=S4Vectors::DataFrame(clinical[colnames(expr),,drop=FALSE]))
    stopifnot(identical(dim(se), if (raw) c(5350L,100L) else c(569L,102L)))
    stages <- paste0("concurrent-",key)
    if (raw) stages <- c(stages,"other-after-replace","other-after-close")
    exports <- setNames(file.path("/review/validation",paste0(stages,".tsv")),stages)
    check_ror(se,if (raw) "raw" else "norm","ssp.pam50",exports)
}
