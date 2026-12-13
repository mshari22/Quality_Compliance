-- ==============================================================
-- 1.  CREATE DATABASE (SAFELY)
-- ==============================================================

USE master;
GO

IF DB_ID('Quality_Compliance_DW') IS NULL
BEGIN
    CREATE DATABASE Quality_Compliance_DW;
END
GO

USE Quality_Compliance_DW;
GO

-- ==============================================================
-- 2.  CREATE SCHEMAS
-- ==============================================================

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'dim')
    EXEC ('CREATE SCHEMA dim');
GO

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'fact')
    EXEC ('CREATE SCHEMA fact');
GO

-- ==============================================================
-- 3.  DIMENSION TABLES
-- ==============================================================

-- dim.DimProducts
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimProducts')
BEGIN
    CREATE TABLE dim.DimProducts (
        ProductID INT NOT NULL PRIMARY KEY,
        ProductName NVARCHAR(200) NOT NULL,
        Category NVARCHAR(100) NOT NULL,
        OriginCountry NVARCHAR(100) NOT NULL,
        RatedWattage DECIMAL(10, 2) NOT NULL,
        EnergyClass NVARCHAR(10) NOT NULL -- e.g. A++, A+, A, B, C, D
    );
END
GO

-- dim.DimCity
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimCity')
BEGIN
    CREATE TABLE dim.DimCity (
        CityID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        CityName NVARCHAR (100) NOT NULL,
        Region NVARCHAR (100) NOT NULL
    );
END
GO

-- dim.DimDate
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('dim') AND name = 'DimDate')
BEGIN
    CREATE TABLE dim.DimDate (
        DateID INT NOT NULL PRIMARY KEY, -- Format: YYYYMMDD
        FullDate DATE NOT NULL,
        Year INT NOT NULL,
        Quarter INT NOT NULL,
        Month INT NOT NULL,
        MonthName NVARCHAR (20) NOT NULL,
        IsWeekend BIT NOT NULL
    );
END
GO

-- ==============================================================
-- 4.  FACT TABLE & LOGS
-- ==============================================================

-- fact.FactInspections
IF EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('fact') AND name = 'FactInspections')
BEGIN
    DROP TABLE fact.FactInspections;
END
GO

CREATE TABLE fact.FactInspections
(
    InspectionID      INT             NOT NULL  PRIMARY KEY,
    ProductID         INT             NOT NULL,
    DateID            INT             NOT NULL,
    MeasuredWattage   DECIMAL(10, 2)  NOT NULL,
    CityID            INT             NOT NULL,
    Result            NVARCHAR(10)    NOT NULL,     -- 'Pass' or 'Fail'

    CONSTRAINT FK_Inspections_Products FOREIGN KEY (ProductID) REFERENCES dim.DimProducts (ProductID),
    CONSTRAINT FK_Inspections_City FOREIGN KEY (CityID) REFERENCES dim.DimCity (CityID),
    CONSTRAINT FK_Inspections_Date FOREIGN KEY (DateID) REFERENCES dim.DimDate (DateID),
    CONSTRAINT CK_Inspections_Result CHECK (Result IN ('Pass', 'Fail'))
);
GO

-- fact.Quarantine_Logs
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('fact') AND name = 'Quarantine_Logs')
BEGIN
    CREATE TABLE fact.Quarantine_Logs (
        LogID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        RawData NVARCHAR (MAX) NULL,
        ErrorMessage NVARCHAR (500) NULL,
        SourceFile NVARCHAR (260) NULL,
        DetectionTimestamp DATETIME2 NOT NULL DEFAULT GETDATE ()
    );
END
GO

-- fact.Quarantine_Alerts
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE schema_id = SCHEMA_ID('fact') AND name = 'Quarantine_Alerts')
BEGIN
    CREATE TABLE fact.Quarantine_Alerts (
        AlertID INT IDENTITY (1, 1) NOT NULL PRIMARY KEY,
        AlertDate DATETIME2 NOT NULL DEFAULT GETDATE (),
        FailedRecords INT NOT NULL,
        TotalRecords INT NOT NULL,
        QuarantineRate DECIMAL(5, 2) NOT NULL, -- e.g. 5.43 for 5.43%
        AlertMessage NVARCHAR (500) NOT NULL
    );
END
GO

-- ==============================================================
-- 5.  OPTIONAL INDEXES
-- ==============================================================

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_ProductID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_FactInspections_ProductID ON fact.FactInspections (ProductID);
END
GO

-- Replace old InspectionDate index with DateID and CityID indexes
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_DateID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_FactInspections_DateID ON fact.FactInspections (DateID);
END
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_FactInspections_CityID' AND object_id = OBJECT_ID('fact.FactInspections'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_FactInspections_CityID ON fact.FactInspections (CityID);
END
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_Quarantine_DetectionTimestamp' AND object_id = OBJECT_ID('fact.Quarantine_Logs'))
BEGIN
    CREATE NONCLUSTERED INDEX IX_Quarantine_DetectionTimestamp ON fact.Quarantine_Logs (DetectionTimestamp);
END
GO

PRINT '✅  Master Schema execution completed. All tables safely evaluated.';
GO

-- ==============================================================
-- 6.  POPULATE STATIC DATA (DimCity & DimDate)
-- ==============================================================

-- Populate DimCity
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Riyadh') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Riyadh', 'Central');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Buraidah') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Buraidah', 'Central');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Jeddah') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Jeddah', 'Western');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Mecca') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Mecca', 'Western');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Medina') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Medina', 'Western');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Taif') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Taif', 'Western');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Yanbu') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Yanbu', 'Western');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Dammam') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Dammam', 'Eastern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Khobar') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Khobar', 'Eastern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Dhahran') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Dhahran', 'Eastern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Jubail') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Jubail', 'Eastern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Abha') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Abha', 'Southern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Najran') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Najran', 'Southern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Tabuk') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Tabuk', 'Northern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Hail') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Hail', 'Northern');
IF NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = 'Other') INSERT INTO dim.DimCity (CityName, Region) VALUES ('Other', 'Other');
GO

-- Populate DimDate (Years 2022 - 2026 to cover all generated data)
DECLARE @StartDate DATE = '2022-01-01';
DECLARE @EndDate DATE = '2026-12-31';

WHILE @StartDate <= @EndDate
BEGIN
    DECLARE @DateID INT = CAST(FORMAT(@StartDate, 'yyyyMMdd') AS INT);
    
    IF NOT EXISTS (SELECT 1 FROM dim.DimDate WHERE DateID = @DateID)
    BEGIN
        INSERT INTO dim.DimDate (DateID, FullDate, Year, Quarter, Month, MonthName, IsWeekend)
        VALUES (
            @DateID,
            @StartDate,
            YEAR(@StartDate),
            DATEPART(QUARTER, @StartDate),
            MONTH(@StartDate),
            DATENAME(MONTH, @StartDate),
            CASE WHEN DATEPART(WEEKDAY, @StartDate) IN (6, 7) THEN 1 ELSE 0 END -- Assuming Fri/Sat weekend
        );
    END
    SET @StartDate = DATEADD(DAY, 1, @StartDate);
END
GO

PRINT '✅  Static data populated for DimCity and DimDate.';
GO