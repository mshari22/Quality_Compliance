-- SQL Server 2019+. Only migrate the legacy City / InspectionDate layout.
USE Quality_Compliance_DW;
GO

SET XACT_ABORT ON;

IF DB_NAME() <> N'Quality_Compliance_DW'
    THROW 50000, 'Wrong database. Migration cancelled.', 1;

IF OBJECT_ID(N'fact.FactInspections', N'U') IS NULL
    THROW 50001, 'Run 01_setup_schema.sql first.', 1;

IF COL_LENGTH('fact.FactInspections', 'City') IS NULL
   AND COL_LENGTH('fact.FactInspections', 'InspectionDate') IS NULL
   AND COL_LENGTH('fact.FactInspections', 'CityID') IS NOT NULL
   AND COL_LENGTH('fact.FactInspections', 'DateID') IS NOT NULL
BEGIN
    PRINT 'FactInspections already uses dimension keys. No migration needed.';
    RETURN;
END;

IF COL_LENGTH('fact.FactInspections', 'City') IS NULL
   OR COL_LENGTH('fact.FactInspections', 'InspectionDate') IS NULL
    THROW 50002, 'Incomplete legacy schema. Check City and InspectionDate before migration.', 1;

BEGIN TRY
    BEGIN TRANSACTION;

    IF OBJECT_ID(N'dim.DimCity', N'U') IS NULL
        CREATE TABLE dim.DimCity (
            CityID INT IDENTITY(1, 1) NOT NULL PRIMARY KEY,
            CityName NVARCHAR(100) NOT NULL UNIQUE,
            Region NVARCHAR(100) NOT NULL
        );

    IF OBJECT_ID(N'dim.DimDate', N'U') IS NULL
        CREATE TABLE dim.DimDate (
            DateID INT NOT NULL PRIMARY KEY,
            FullDate DATE NOT NULL,
            Year INT NOT NULL,
            Quarter INT NOT NULL,
            Month INT NOT NULL,
            MonthName NVARCHAR(20) NOT NULL,
            IsWeekend BIT NOT NULL
        );

    IF OBJECT_ID(N'fact.Quarantine_Alerts', N'U') IS NULL
        CREATE TABLE fact.Quarantine_Alerts (
            AlertID INT IDENTITY(1, 1) NOT NULL PRIMARY KEY,
            AlertDate DATETIME2 NOT NULL DEFAULT GETDATE(),
            FailedRecords INT NOT NULL,
            TotalRecords INT NOT NULL,
            QuarantineRate DECIMAL(5, 2) NOT NULL,
            AlertMessage NVARCHAR(500) NOT NULL
        );

    IF COL_LENGTH('fact.FactInspections', 'CityID') IS NULL
        ALTER TABLE fact.FactInspections ADD CityID INT NULL;
    IF COL_LENGTH('fact.FactInspections', 'DateID') IS NULL
        ALTER TABLE fact.FactInspections ADD DateID INT NULL;

    -- Compile column references only after the legacy layout is confirmed and keys exist.
    EXEC sys.sp_executesql N'
        INSERT INTO dim.DimCity (CityName, Region)
        SELECT DISTINCT TRIM(f.City),
            CASE
                WHEN TRIM(f.City) IN (''Riyadh'', ''Buraidah'') THEN ''Central''
                WHEN TRIM(f.City) IN (''Jeddah'', ''Mecca'', ''Medina'', ''Taif'', ''Yanbu'') THEN ''Western''
                WHEN TRIM(f.City) IN (''Dammam'', ''Khobar'', ''Dhahran'', ''Jubail'') THEN ''Eastern''
                WHEN TRIM(f.City) IN (''Abha'', ''Najran'') THEN ''Southern''
                WHEN TRIM(f.City) IN (''Tabuk'', ''Hail'') THEN ''Northern''
                ELSE ''Other''
            END
        FROM fact.FactInspections AS f WITH (UPDLOCK, HOLDLOCK)
        WHERE NOT EXISTS (SELECT 1 FROM dim.DimCity WHERE CityName = TRIM(f.City));

        IF EXISTS (SELECT CityName FROM dim.DimCity GROUP BY CityName HAVING COUNT(*) > 1)
            THROW 50003, ''Ambiguous city mapping. Check DimCity.'', 1;

        INSERT INTO dim.DimDate (DateID, FullDate, Year, Quarter, Month, MonthName, IsWeekend)
        SELECT DISTINCT CONVERT(INT, CONVERT(CHAR(8), f.InspectionDate, 112)),
               f.InspectionDate, YEAR(f.InspectionDate), DATEPART(QUARTER, f.InspectionDate),
               MONTH(f.InspectionDate), DATENAME(MONTH, f.InspectionDate),
               CASE WHEN (DATEDIFF(DAY, ''19000101'', f.InspectionDate) % 7 + 7) % 7 IN (4, 5)
                    THEN 1 ELSE 0 END
        FROM fact.FactInspections AS f
        WHERE NOT EXISTS (
            SELECT 1 FROM dim.DimDate
            WHERE DateID = CONVERT(INT, CONVERT(CHAR(8), f.InspectionDate, 112))
        );

        UPDATE f SET CityID = COALESCE(f.CityID, c.CityID), DateID = COALESCE(f.DateID, d.DateID)
        FROM fact.FactInspections AS f
        JOIN dim.DimCity AS c ON c.CityName = TRIM(f.City)
        JOIN dim.DimDate AS d ON d.DateID = CONVERT(INT, CONVERT(CHAR(8), f.InspectionDate, 112))
        WHERE f.CityID IS NULL OR f.DateID IS NULL;

        IF EXISTS (
            SELECT 1 FROM fact.FactInspections AS f
            LEFT JOIN dim.DimCity AS c ON c.CityID = f.CityID AND c.CityName = TRIM(f.City)
            LEFT JOIN dim.DimDate AS d ON d.DateID = f.DateID AND d.FullDate = f.InspectionDate
            WHERE c.CityID IS NULL OR d.DateID IS NULL
               OR f.DateID <> CONVERT(INT, CONVERT(CHAR(8), f.InspectionDate, 112))
        )
            THROW 50004, ''Unmapped or conflicting inspection keys. Migration cancelled.'', 1;
    ';

    IF COLUMNPROPERTY(OBJECT_ID('fact.FactInspections'), 'CityID', 'AllowsNull') = 1
        EXEC (N'ALTER TABLE fact.FactInspections ALTER COLUMN CityID INT NOT NULL');
    IF COLUMNPROPERTY(OBJECT_ID('fact.FactInspections'), 'DateID', 'AllowsNull') = 1
        EXEC (N'ALTER TABLE fact.FactInspections ALTER COLUMN DateID INT NOT NULL');

    IF OBJECT_ID(N'fact.FK_Inspections_City', N'F') IS NULL
        EXEC (N'ALTER TABLE fact.FactInspections WITH CHECK ADD CONSTRAINT FK_Inspections_City
               FOREIGN KEY (CityID) REFERENCES dim.DimCity (CityID)');
    IF OBJECT_ID(N'fact.FK_Inspections_Date', N'F') IS NULL
        EXEC (N'ALTER TABLE fact.FactInspections WITH CHECK ADD CONSTRAINT FK_Inspections_Date
               FOREIGN KEY (DateID) REFERENCES dim.DimDate (DateID)');

    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID('fact.FactInspections')
                   AND name = 'IX_FactInspections_CityID')
        EXEC (N'CREATE INDEX IX_FactInspections_CityID ON fact.FactInspections (CityID)');
    IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE object_id = OBJECT_ID('fact.FactInspections')
                   AND name = 'IX_FactInspections_DateID')
        EXEC (N'CREATE INDEX IX_FactInspections_DateID ON fact.FactInspections (DateID)');

    DROP INDEX IF EXISTS IX_FactInspections_InspectionDate ON fact.FactInspections;
    EXEC (N'ALTER TABLE fact.FactInspections DROP COLUMN City, InspectionDate');
    COMMIT TRANSACTION;
    PRINT 'Legacy inspections migrated to dimension keys.';
END TRY
BEGIN CATCH
    IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
    THROW;
END CATCH;
GO
